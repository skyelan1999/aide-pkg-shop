import hashlib,io,json,re,tempfile,unittest,zipfile
from pathlib import Path
from build_catalog import load_listings
from verify_catalog import validate_host_metadata,verify_package_manifest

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
if __name__=='__main__':unittest.main()
