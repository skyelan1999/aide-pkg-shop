#!/usr/bin/env python3
"""Verify every catalog package and assemble only public site files for Pages."""
import base64, hashlib, io, json, shutil, stat, subprocess, zipfile
from urllib.parse import urlsplit
from pathlib import Path
import argparse
from market_parts import build_parts, verify_parts
from routing import build_index,metadata
from build_catalog import RETIRED_PLUGIN_IDS,load_listings,validate_host_features
from bundled_package import CLIENT_LIMIT, COMMERCIAL_CLIENT_IDS, validate_bundle_metadata, verify_bundled_package
ROOT=Path(__file__).resolve().parents[1]
def validate_private(p):
 assert p.get('distribution')=='private'
 assert not any(p.get(k) for k in ('package','sha256','bytes')) and 'bundledPackage' not in p
 assert not (ROOT/'packages'/p['id']).exists(), 'private packages must never enter the public repository'
 c=p['commerce'];assert c['status'] in ('coming_soon','available') and c['model']=='perpetual-major'
 assert len(c.get('publicKeys',{}))<=8
 for key in c.get('publicKeys',{}).values():assert len(base64.b64decode(key,validate=True))==32
 if c['status']=='available':assert c.get('publicKeys'), 'publisher keys required before sale'
 if c.get('purchaseURL'):
  u=urlsplit(c['purchaseURL']);assert u.scheme=='https' and u.hostname and not u.username and not u.password and not u.fragment

# Aide RC6 checks UTF-8 byte lengths before accepting the whole catalog.
# Keep this gate in publishing CI, including manually edited listings.
def validate_host_metadata(entry):
 ident=entry['id']
 for field,limit in {'name':160,'description':4096,'readme':32768,'permissions':4096,'trustNotice':4096,'changelog':32768}.items():
  value=entry.get(field,'')
  assert isinstance(value,str) and len(value.encode('utf-8'))<=limit, f'{ident}: {field} exceeds Aide host limit of {limit} UTF-8 bytes or is not text'
 assert entry.get('name'), f'{ident}: Aide host requires a name'
 for field,limit in {'dependencies':16,'features':16,'platforms':3,'screenshots':6}.items():
  values=entry.get(field,[])
  assert isinstance(values,list) and len(values)<=limit, f'{ident}: {field} exceeds Aide host limit of {limit} items or is not a list'
 for dependency in entry.get('dependencies',[]):
  assert isinstance(dependency,str) and len(dependency.encode('utf-8'))<=512, f'{ident}: dependency exceeds Aide host limit of 512 UTF-8 bytes or is not text'

PRIVATE_SUFFIXES = ('.ppupdate', '.ppcore', '.prequest', '.pprequest', '.plicense', '.pem', '.key', '.license.json')

def verify_package_manifest(z, ident, version):
 names=z.namelist()
 assert len(names)==len(set(names)), 'duplicate ZIP entry'
 prefix=''
 if 'manifest.json' not in names:
  prefix=ident+'/'
  assert prefix+'manifest.json' in names and all(n.startswith(prefix) for n in names), 'ZIP must have a flat root or a single plugin-ID wrapper'
 m=json.loads(z.read(prefix+'manifest.json'))
 assert m['id']==ident and m['version']==version
 if ident in COMMERCIAL_CLIENT_IDS:
  flags=m.get('commercial',{})
  assert flags.get('offlineLicense') is True and flags.get('coreRequired') is True, 'commercial client required'
  assert not z.comment, 'commercial ZIP must not contain a comment'
  for member in names:
   rel=member[len(prefix):].lower()
   assert not rel.endswith(PRIVATE_SUFFIXES+('.go','.py','.pyc','.map','.exe','.pp','.zip')), 'restricted client file: '+rel
   assert Path(rel).name not in {'issuer-state.json','pp-issuer','pp-worker','connection.json'}, 'restricted client file: '+rel
   assert not rel.endswith('content-keys.json'), 'restricted client file: '+rel
   assert not z.getinfo(member).comment and b'PRIVATE KEY-----' not in z.read(member), 'restricted client content'
 entry=m['main']
 assert isinstance(entry,str) and entry and not entry.startswith('/') and '\\' not in entry and '..' not in Path(entry).parts
 assert prefix+entry in names and not z.getinfo(prefix+entry).is_dir(), 'plugin entrypoint missing'

def main(prepare=False):
 if not __debug__:raise RuntimeError('Catalog verification requires Python assertions')
 d=json.loads((ROOT/'catalog.json').read_text());assert d['schemaVersion']==1
 assert all(p.get('routing') is not None for p in d['plugins']+d.get('privateListings',[])), 'routing metadata missing; run python3 scripts/routing.py'
 assert json.loads((ROOT/'routing.json').read_text())==build_index(d), 'routing index stale; run python3 scripts/routing.py'
 items=d['plugins']+d.get('privateListings',[])
 catalog_by_id={p['id']:p for p in items}
 assert not RETIRED_PLUGIN_IDS.intersection(catalog_by_id), 'retired plugin must not be published'
 for listing in load_listings():
  expected=dict(listing,routing=metadata(listing))
  assert catalog_by_id.get(listing['id'])==expected, 'listing/catalog/routing mismatch; rebuild catalog: '+listing['id']
 assert all(p.get('distribution','public')=='public' for p in d['plugins'])
 assert all(p.get('distribution')=='private' for p in d.get('privateListings',[]))
 assert 0<len(items)<=200;seen=set();total=0
 for p in items:
  assert p['id'] not in seen;seen.add(p['id']);assert p['kind']=='plugin'
  validate_host_metadata(p)
  validate_host_features(p)
  validate_bundle_metadata(p)
  if p.get('distribution')=='private':
   validate_private(p)
   continue
  assert p.get('distribution','public')=='public' and not p.get('commerce')
  name=p['package'];assert name.startswith('packages/'+p['id']+'/') and '..' not in Path(name).parts and '\\' not in name
  path=ROOT/name
  assert not path.is_symlink() and 0<path.stat().st_size==p['bytes']<=CLIENT_LIMIT
  raw=path.read_bytes();assert len(raw)==p['bytes']
  assert hashlib.sha256(raw).hexdigest()==p['sha256']
  with zipfile.ZipFile(io.BytesIO(raw)) as z:
   assert len(z.infolist())<=256
   expanded=0
   for entry in z.infolist():
    assert not entry.filename.startswith('/') and '..' not in Path(entry.filename).parts and not stat.S_ISLNK(entry.external_attr>>16)
    assert entry.orig_filename==entry.filename and '\\' not in entry.filename and not entry.flag_bits&1
    expanded+=entry.file_size
   assert expanded<=64*1024*1024 and z.testzip() is None
   verify_package_manifest(z,p['id'],p['version'])
  total+=len(raw)
  if 'bundledPackage' in p:
   bundle=p['bundledPackage'];path=ROOT/bundle['package']
   assert not path.is_symlink() and path.stat().st_size==bundle['bytes']
   verify_bundled_package(path.read_bytes(),p,raw)
   total+=bundle['bytes']
 private_ids=[p['id'].lower() for p in items if p.get('distribution')=='private']
 english=json.loads((ROOT/'catalog-en.json').read_text());assert english['schemaVersion']==1 and isinstance(english['plugins'],dict)
 assert set(english['plugins'])==seen, 'English catalog must cover exactly the published listing IDs'
 allowed={'name','description','dependencies','permissions','trustNotice','license','priceLabel','resourceTitles'}
 for ident,text in english['plugins'].items():
  assert set(text)<=allowed, 'English overrides must remain display-only: '+ident
  assert all(isinstance(text.get(k),str) and text[k].strip() for k in ('name','description')), 'English name/description required: '+ident
  if 'dependencies' in text:assert isinstance(text['dependencies'],list) and all(isinstance(x,str) for x in text['dependencies'])
  if 'resourceTitles' in text:assert isinstance(text['resourceTitles'],list) and all(isinstance(x,str) for x in text['resourceTitles'])
 for name in subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0'):
  lower=name.lower()
  assert not lower.endswith(PRIVATE_SUFFIXES), 'private keys/customer licenses must not enter marketplace: '+name
  assert not (lower.endswith('.zip') and any(ident in lower for ident in private_ids)), 'private ZIP must not enter public repository: '+name
 out=ROOT/'public';out.mkdir(exist_ok=True)
 # Generated output only: remove stale package copies before publishing a new catalog.
 if (out/'packages').exists():shutil.rmtree(out/'packages')
 for filename in ['index.html','market.css','market.js','favicon.svg','catalog.json','catalog-en.json','routing.json']:
  shutil.copyfile(ROOT/filename,out/filename)
 (out/'en').mkdir(exist_ok=True)
 shutil.copyfile(ROOT/'en/index.html',out/'en/index.html')
 for p in items:
  if p.get('distribution')=='private':continue
  for artifact in (p,p.get('bundledPackage')):
   if artifact:
    target=out/artifact['package'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/artifact['package'],target)
    assert hashlib.sha256(target.read_bytes()).hexdigest()==artifact['sha256']
 (out/'.nojekyll').write_text('')
 print(f'PASS {len(seen)} listings, {len(seen)-len(private_ids)} public packages, {len(private_ids)} private listings, {total} public bytes; public site assembled')
 if prepare:build_parts(ROOT,d)
 print(f'PASS {verify_parts(ROOT,d)} public plugin parts match the original ZIPs')
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--prepare-parts',action='store_true',help='regenerate parts/ for the current public catalog before verification')
 main(parser.parse_args().prepare_parts)
