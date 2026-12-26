import base64,hashlib,io,json,re,tempfile,unittest,zipfile
from pathlib import Path
from build_catalog import load_listings
from verify_catalog import validate_host_metadata,verify_package_manifest
from bundled_package import BUNDLE_FEATURE,BUNDLE_LIMIT,CLIENT_LIMIT,verify_bundled_package

class PublicListingTest(unittest.TestCase):
 def listing(self,**changes):
  return dict(id='example',kind='plugin',distribution='public',package='packages/example/1.0.0-test.zip',sha256='a'*64,bytes=123,**changes)
 def load(self,item):
  with tempfile.TemporaryDirectory() as directory:
   p=Path(directory);(p/'example.json').write_text(json.dumps(item));return load_listings(p)
 def test_public_screenshots_remain_compatible_with_existing_hosts(self):
  root=Path(__file__).resolve().parents[1]
  provenance=json.loads((root/'screenshots/provenance.json').read_text())
  expected={image['path']:image for source in provenance['sources'] for image in source['images']}
  found=set()
  for item in load_listings():
   for url in item.get('screenshots',[]):
    match=re.fullmatch(r'https://raw[.]githubusercontent[.]com/skyelan1999/aide-pkg-shop/([a-f0-9]{40})/(screenshots/[^?#]+)',url)
    self.assertIsNotNone(match, 'older hosts only accept official shop screenshots')
    commit,path=match.groups();record=expected[path]
    # Pages uses a shallow checkout; provenance checks need only published tree bytes.
    raw=(root/path).read_bytes()
    self.assertEqual(hashlib.sha256(raw).hexdigest(),record['sha256'])
    self.assertEqual(len(raw),record['bytes']);found.add(path)
  retired={image['path'] for source in provenance['sources'] if source.get('retiredFromMarket') for image in source['images']}
  self.assertEqual(found,set(expected)-retired)
  for path in retired:
   raw=(root/path).read_bytes();record=expected[path]
   self.assertEqual(hashlib.sha256(raw).hexdigest(),record['sha256'])
   self.assertEqual(len(raw),record['bytes'])
 def test_public_listing_survives_catalog_rebuild(self):
  item=self.listing();self.assertEqual(self.load(item),[item])
 def test_normal_clients_keep_size_limit_and_cannot_claim_bundled_delivery(self):
  for change in [dict(bytes=CLIENT_LIMIT+1),dict(bytes=1.5),dict(features=[BUNDLE_FEATURE]),dict(bundledPackage={})]:
   with self.assertRaises(AssertionError):self.load(dict(self.listing(),**change))
 def test_rejects_private_payloads_collisions_and_unsafe_public_paths(self):
  for field,value in [('distribution','private'),('package','packages/example/../../secret.zip'),('sha256','invalid'),('bytes',0),('commerce',{'status':'available'})]:
   item=self.listing();item[field]=value
   with self.assertRaises(AssertionError):self.load(item)
 def test_rejects_retired_office_even_with_valid_package(self):
  item=self.listing()
  item.update(id='office',package='packages/office/1.3.0-a1f8e9e505af.zip')
  with self.assertRaisesRegex(AssertionError, 'retired plugin'):self.load(item)
 def test_host_features_are_capability_ids_not_display_copy(self):
  valid=self.listing(features=['plugin-tool-images-v1'], description='查看分支树和拓扑图')
  self.assertEqual(self.load(valid),[valid])
  with self.assertRaisesRegex(AssertionError,'host capability IDs'):
   self.load(self.listing(features=['独立 Git 日志、分支树和拓扑图']))
 def test_source_compatibility_is_explicit_bounded_and_preserved(self):
  valid=dict(minAideVersion='0.1.17.6 RC1',features=['provider-support-usd-v1'])
  self.assertEqual(self.load(self.listing(sourceCompatibility=valid))[0]['sourceCompatibility'],valid)
  for c in [dict(valid,features=[]),dict(valid,minAideVersion='bad'),dict(valid,features=['unknown space']),dict(valid,features=['x','x'])]:
   with self.assertRaises(AssertionError):self.load(self.listing(sourceCompatibility=c))
 def test_host_metadata_counts_utf8_bytes_not_characters(self):
  item=self.listing(name='Terminal',readme='终'*10922+'ok')
  validate_host_metadata(item)  # Exactly 32 KiB.
  with self.assertRaisesRegex(AssertionError,'example: readme'):
   validate_host_metadata(dict(item,readme=item['readme']+'x'))
  with self.assertRaisesRegex(AssertionError,'example: dependency'):
   validate_host_metadata(dict(item,dependencies=['终'*171]))
  with self.assertRaisesRegex(AssertionError,'example: dependencies'):
   validate_host_metadata(dict(item,dependencies=['a']*17))
 def test_commercial_client_has_no_private_delivery_files(self):
  for ident in ('professional-project','pp-customer','pp-leadership'):
   for extra in (None,'private/device.plicense','app.PPUPDATE','keys/issuer.pem','app.ppcore','dev/worker.py','pp-issuer','issuer-state.json','x-content-keys.json','connection.json'):
    with self.subTest(ident=ident,extra=extra):
     buf=io.BytesIO()
     with zipfile.ZipFile(buf,'w') as z:
      z.writestr('manifest.json',json.dumps(dict(id=ident,version='1',main='index.js',commercial=dict(offlineLicense=True,coreRequired=True))))
      z.writestr('index.js','')
      if extra:z.writestr(extra,'synthetic')
     with zipfile.ZipFile(buf) as z:
      if extra:
       with self.assertRaisesRegex(AssertionError,'restricted client file'):verify_package_manifest(z,ident,'1')
      else:verify_package_manifest(z,ident,'1')
 def test_commercial_client_requires_both_flags(self):
  for flags in ({},{'coreRequired':True},{'offlineLicense':True}):
   buf=io.BytesIO()
   with zipfile.ZipFile(buf,'w') as z:
    z.writestr('manifest.json',json.dumps(dict(id='pp-customer',version='1',main='index.js',commercial=flags)))
    z.writestr('index.js','')
   with zipfile.ZipFile(buf) as z:
    with self.assertRaisesRegex(AssertionError,'commercial client required'):verify_package_manifest(z,'pp-customer','1')
 def test_package_manifest_accepts_only_a_flat_root_or_plugin_id_wrapper(self):
  for prefix,extra,valid in [('',None,True),('example/',None,True),('other/',None,False),('example/','outside.js',False),('example/','example/index.js/',False)]:
   buf=io.BytesIO()
   with zipfile.ZipFile(buf,'w') as z:
    z.writestr(prefix+'manifest.json',json.dumps({'id':'example','version':'1.0.0','main':'index.js'}))
    z.writestr(prefix+'index.js' if extra!='example/index.js/' else extra,'')
    if extra=='outside.js':z.writestr(extra,'')
   with zipfile.ZipFile(buf) as z:
    if valid:verify_package_manifest(z,'example','1.0.0')
    else:
     with self.assertRaises(AssertionError):verify_package_manifest(z,'example','1.0.0')
class BundledPackageTest(unittest.TestCase):
 @staticmethod
 def encoded(size):
  return base64.urlsafe_b64encode(bytes(size)).decode().rstrip('=')
 @staticmethod
 def raw(value):
  return json.dumps(value,separators=(',',':')).encode()
 @staticmethod
 def archive(files,compression=zipfile.ZIP_STORED):
  buf=io.BytesIO()
  with zipfile.ZipFile(buf,'w',compression=compression) as z:
   for name,body in files.items():z.writestr(name,body)
  return buf.getvalue()
 def artifact(self,raw):
  sha=hashlib.sha256(raw).hexdigest()
  return dict(package=f'packages/{self.ident}/1.2.0-{sha[:12]}.zip',sha256=sha,bytes=len(raw))
 def setUp(self):
  self.ident='pp-customer'
  m=dict(id=self.ident,main='index.js',version='1.2.0',commercial=dict(coreRequired=True,offlineLicense=True))
  self.client=self.archive({'manifest.json':self.raw(m),'index.js':'module.exports = {}'})
  self.item=dict(id=self.ident,version=m['version'],kind='plugin',distribution='public',activationRequired=True,
                 features=[BUNDLE_FEATURE],**self.artifact(self.client))
  bundle=dict(schema=1,product=self.ident,version='1.0.0',nonce=self.encoded(12),ciphertext=self.encoded(24))
  pairing=dict(product=self.ident,version='1.0.0',bundleDigest=hashlib.sha256(self.raw(bundle)).hexdigest())
  sealed=dict(**pairing,ephemeral=self.encoded(65),salt=self.encoded(32),nonce=self.encoded(12),ciphertext=self.encoded(48))
  update=dict(**pairing,keyId='fixture',clientVersion=m['version'],clientSHA256=self.item['sha256'],recipients={'a'*64:sealed})
  self.envelope=dict(update=update,signature=self.encoded(64),bundle=bundle)
 def package(self,compression=zipfile.ZIP_STORED,**files):
  entries={'client.zip':self.client,'core.ppupdate':self.raw(self.envelope)}
  entries.update(files)
  raw=self.archive(entries,compression)
  self.item['bundledPackage']=self.artifact(raw)
  return raw
 def test_catalog_keeps_standalone_client_and_allows_signed_delivery_metadata(self):
  raw=self.package()
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'bundle.json';p.write_text(json.dumps(self.item))
   self.assertEqual(load_listings(Path(d)),[self.item])
   for bad in [dict(features=[]),dict(activationRequired=False),dict(id='other'),dict(distribution='private')]:
    p.write_text(json.dumps(dict(self.item,**bad)))
    with self.assertRaises(AssertionError):load_listings(Path(d))
  verify_bundled_package(raw,self.item,self.client)
 def test_rejects_bundle_metadata_mismatch_and_oversize(self):
  raw=self.package()
  for change in [dict(package='packages/../test.zip'),dict(bytes=BUNDLE_LIMIT+1),dict(bytes=len(raw)-1),
                 dict(sha256='0'*64),dict(extra='file')]:
   bad=dict(self.item,bundledPackage=dict(self.item['bundledPackage'],**change))
   with self.assertRaises(AssertionError):verify_bundled_package(raw,bad,self.client)
  with self.assertRaises(AssertionError):verify_bundled_package(raw[:-1]+b'x',self.item,self.client)
 def test_rejects_extra_members_compressed_delivery_and_different_client(self):
  for args in [{'nested/state.json':'{}'},{'client.zip':self.client+b'x'},{'compression':zipfile.ZIP_DEFLATED}]:
   raw=self.package(**args)
   with self.assertRaises(AssertionError):verify_bundled_package(raw,self.item,self.client)
  raw=self.package()+b'unindexed'
  self.item['bundledPackage']=self.artifact(raw)
  with self.assertRaises(AssertionError):verify_bundled_package(raw,self.item,self.client)
 def test_rejects_mismatched_and_unexpected_envelope_fields(self):
  for field,change in [('update',dict(clientSHA256='0'*64)),('update',dict(product='pp-leadership')),
                       ('update',dict(clientVersion='1.2.1')),('bundle',dict(version='0.9.0')),
                       ('bundle',dict(ciphertext=self.encoded(25))),('update',dict(recipients={'user':{}})),
                       ('update',dict(license='unexpected')),(None,dict(secret='unexpected')),(None,dict(signature=''))]:
   doc=json.loads(self.raw(self.envelope))
   (doc[field] if field else doc).update(change)
   raw=self.package(**{'core.ppupdate':self.raw(doc)})
   with self.assertRaises(AssertionError):verify_bundled_package(raw,self.item,self.client)

if __name__=='__main__':unittest.main()
