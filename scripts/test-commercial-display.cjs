'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'../market.js'),'utf8');
const {webcrypto,createHash}=require('node:crypto');
const context=vm.createContext({URL,AbortController,clearTimeout,setTimeout,TextDecoder,atob,crypto:webcrypto,base:'../',english:true});
vm.runInContext(src.slice(src.indexOf('function safePackage('),src.indexOf('function routingTerm(')),context);
const feature='bundled-license-core-v1',MiB=1024*1024;
const item=JSON.parse(fs.readFileSync(path.join(__dirname,'../listings/pp-customer.json'),'utf8'));
assert.equal(item.activationRequired,true);assert.equal(item.distribution,'public');assert(!item.commerce);
assert(item.license.includes('需离线激活'));assert(item.description.includes('business@sklastu.com'));
for(const id of ['professional-project','pp-leadership','pp-customer']){
 const licensed=JSON.parse(fs.readFileSync(path.join(__dirname,'../listings/'+id+'.json'),'utf8'));
 assert.equal(licensed.distribution,'public',id);assert.equal(licensed.activationRequired,true,id);assert(!licensed.commerce,id);
 assert(licensed.name.includes('商业版'),id);assert(!licensed.name.includes('筹备'),id);assert(!licensed.features.includes('private-plugin-v1'),id);
 assert(licensed.readme.includes('.plicense')&&licensed.readme.includes('.prequest'),id);
 assert.deepEqual(licensed.resources,[],id);
 assert(!JSON.stringify(licensed).includes('/aide-commercial-downloads/'),id);
 assert(context.safePackage(licensed),id);
 if(licensed.bundledPackage){
  assert(licensed.features.includes(feature),id);
  assert.equal(context.downloadPackage(licensed),licensed.bundledPackage,id);
  assert(licensed.readme.includes(feature),id);
 }else assert(licensed.dependencies.some(s=>s.includes('.ppupdate')),id);
 assert(licensed.description.includes('business@sklastu.com'),id);
 assert.equal(licensed.source,'https://github.com/skyelan1999/aide-pkg-shop/blob/main/docs/'+id+'.md',id);
 assert.equal(licensed.readme,fs.readFileSync(path.join(__dirname,'../docs/'+id+'.md'),'utf8').trim(),id);
 assert(!licensed.readme.includes('/aide-pkg-shop/releases/'),id);
}
// Retain the historical URL policy tests without a live distribution link.
const resource={title:'Example',url:'https://github.com/skyelan1999/aide-commercial-downloads/releases/download/test/example.zip',bytes:1024,sha256:'a'.repeat(64)};assert(context.safeResource(resource));
assert(!context.safeResource({...resource,url:resource.url.replace('/aide-commercial-downloads/','/aide-pkg-shop/')}));

for(const url of ['http://github.com/skyelan1999/aide-pkg-shop/releases/download/v1/a.zip','https://github.com.evil.test/skyelan1999/aide-pkg-shop/releases/download/v1/a.zip','https://user:pass@github.com/skyelan1999/aide-pkg-shop/releases/download/v1/a.zip','https://github.com/another/repo/releases/download/v1/a.zip',resource.url+'?token=secret',resource.url+'#fragment','javascript:alert(1)','https://github.com:444/skyelan1999/aide-pkg-shop/releases/download/v1/a.zip'])assert(!context.safeResource({...resource,url}),url);
for(const changes of [{sha256:'invalid'},{bytes:0},{bytes:1.5},{bytes:300*1024*1024}])assert(!context.safeResource({...resource,...changes}));
assert(!src.includes('个免费'));assert(src.includes("p.activationRequired?'发行说明 ↗':'查看源码 ↗'"));
const artifact=(id,sha256,bytes)=>({package:'packages/'+id+'/1.0.0-'+sha256.slice(0,12)+'.zip',sha256,bytes});
const listing=id=>({id,version:'1.0.0',distribution:'public',activationRequired:true,features:[feature],
 ...artifact(id,'a'.repeat(64),1024),bundledPackage:artifact(id,'b'.repeat(64),96*MiB)});
for(const id of ['professional-project','pp-leadership','pp-customer']){
 const p=listing(id),b=p.bundledPackage;
 assert.equal(context.downloadPackage(p),b);
 assert.equal(context.packageSize(context.downloadPackage(p)),'96.0 MiB');
 for(const change of [{bytes:96*MiB+1},{bytes:0},{bytes:p.bytes},{bytes:1.5},{sha256:'bad'},{sha256:p.sha256},
   {package:'https://example.invalid/file.zip'},{package:p.package},{package:b.package.replace(id,'other')},
   {package:b.package.replace('1.0.0','1.0.1')},{package:b.package.replace('1.0.0','../')},{extra:'file'}]){
  assert(!context.safePackage({...p,bundledPackage:{...b,...change}}));
 }
 for(const change of [{features:[]},{activationRequired:false},{distribution:'private'},{bundledPackage:null},{bytes:24*MiB+1}]){
  assert(!context.safePackage({...p,...change}));
 }
 const {bundledPackage,...noBundle}=p;
 assert(!context.safePackage(noBundle));
 const legacy={...noBundle,features:[],bytes:24*MiB};
 assert.equal(context.downloadPackage(legacy),legacy);
 assert(!context.safePackage({...legacy,bytes:legacy.bytes+1}));
}
assert(!context.safePackage(listing('other')));
async function testDownload(){
 const p=listing('professional-project'),data=Buffer.alloc(2100,1);
 p.bundledPackage=artifact(p.id,createHash('sha256').update(data).digest('hex'),data.length);
 let response=data,declared=data.length;
 context.fetch=async path=>{
  if(path!=='../'+p.bundledPackage.package)throw Error('mirror unavailable');
  return new Response(response,{headers:{'Content-Length':String(declared)}});
 };
 const download=()=>context.verifiedPackageBytes(context.downloadPackage(p));
 assert.deepEqual(Buffer.from(await download()),data);
 response=Buffer.alloc(data.length,2);
 await assert.rejects(download(),/Verification failed/);
 response=data.subarray(0,1024);
 await assert.rejects(download(),/Incomplete download/);
 declared=data.length+1;
 await assert.rejects(download(),/Unexpected download size/);
}
testDownload().then(()=>console.log('PASS commercial ZIP selection, version binding, size and download integrity')).catch(err=>{console.error(err);process.exitCode=1;});
