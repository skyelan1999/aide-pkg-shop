'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const {webcrypto,createHash}=require('node:crypto');
const source=fs.readFileSync(path.join(__dirname,'../market.js'),'utf8');
const ctx=vm.createContext({crypto:webcrypto,english:true,base:'../',TextDecoder,AbortController,clearTimeout,setTimeout,atob});
vm.runInContext(source.slice(source.indexOf('function safePackage('),source.indexOf('function routingTerm(')),ctx);
const hash=data=>createHash('sha256').update(data).digest('hex');
const first=Buffer.alloc(4<<20,0x41),last=Buffer.from('zip end'),zip=Buffer.concat([first,last]);
const artifact={package:'packages/demo/v1.zip',bytes:zip.length,sha256:hash(zip)};
const ref='a'.repeat(40),branch='main',folder='parts/'+artifact.sha256+'/';
const api='/api/v5/repos/skyelan/aide-pkg-shop/';
const object='b'.repeat(40);
async function test(mode){
 const trace=[],steps=[],unexpected=[];
 const short=mode.startsWith('short-');
 ctx.fetch=async (url,opts)=>{
  trace.push(url);
  if(opts.credentials!=='omit'||opts.redirect!=='error'||!opts.signal)unexpected.push(opts);
  if(url==='../'+artifact.package)return mode==='primary'?new Response(zip):new Response(null,{status:404});
  const atom=url.startsWith('https://api.atomgit.com'+api);
  const host=atom?'https://api.atomgit.com':'https://gitee.com';
  const target=host+api;
  if(url===target+'branches/'+branch){
   if(atom&&(mode==='limited'||short))return new Response(null,{status:429});
   return Response.json({commit:atom?{id:ref}:{sha:ref}});
  }
  if(!atom&&url===target+'git/blobs/'+object){
   const data=mode==='short-corrupt'?Buffer.alloc(last.length):last;
   return Response.json({sha:mode==='short-wrong-id'?ref:object,size:data.length,encoding:'base64',content:data.toString('base64')});
  }
  const parent=target+(atom?'raw/':'contents/')+folder;
  const name=url.slice(parent.length).split('?')[0];
  if(url!==parent+name+'?ref='+ref)unexpected.push(url);
  const tail=atom&&mode==='bad-total'?Buffer.from('zip xxx'):last;
  const manifest={schemaVersion:1,sha256:artifact.sha256,bytes:zip.length,partBytes:first.length,parts:[hash(first),hash(tail)]};
  if(atom&&mode==='bad-manifest')manifest.partBytes++;
  let bytes;
  switch(name){
   case 'manifest.json':bytes=Buffer.from(JSON.stringify(manifest));break;
   case '0000.part':bytes=first;break;
   case '0001.part':
    if(atom&&mode==='missing')return new Response(null,{status:404});
    bytes=mode==='both-bad'||(atom&&mode==='corrupt')?Buffer.alloc(last.length):tail;
    break;
   default:unexpected.push(url);throw Error('unexpected request');
  }
  if(atom)return new Response(bytes);
  const raw=short&&name==='0001.part'?bytes.subarray(0,2):bytes;
  return Response.json({type:'file',path:folder+name,sha:mode==='short-unsafe'?'../other':object,
   download_url:'https://example.org/untrusted',encoding:'base64',size:bytes.length,content:raw.toString('base64')});
 };
 const result=ctx.verifiedPackageBytes(artifact,s=>steps.push(s));
 if(mode==='both-bad'||mode==='short-corrupt')await assert.rejects(result,/Verification failed/);
 else if(mode==='short-unsafe'||mode==='short-wrong-id')await assert.rejects(result,/Unexpected download size/);
 else assert.deepEqual(Buffer.from(await result),zip);
 assert.equal(trace.filter(url=>url.includes('git/blobs/')).length,short&&mode!=='short-unsafe'?1:0);
 assert.deepEqual(unexpected,[]);
 assert.equal(trace[0],'../'+artifact.package);
 if(mode==='primary')assert.equal(trace.length,1);
 else{
  assert.equal(trace[1],'https://api.atomgit.com'+api+'branches/'+branch);
  assert.equal(trace.some(u=>u.startsWith('https://gitee.com/')),mode!=='atom');
  assert.ok(steps.some(x=>x.endsWith('2/2')));
  assert.ok(!trace.slice(1).some(u=>u.includes('.zip')));
 }
}
(async()=>{
 for(const mode of ['primary','atom','limited','bad-manifest','corrupt','missing','bad-total','both-bad',
                    'short-recovered','short-wrong-id','short-unsafe','short-corrupt'])await test(mode);
 const small=Buffer.from('tiny');
 const requests=[];
 ctx.fetch=async url=>{requests.push(url);return requests.length===1?new Response(null,{status:429}):new Response(small);};
 assert.deepEqual(Buffer.from(await ctx.verifiedPackageBytes({...artifact,sha256:hash(small),bytes:small.length})),small);
 assert.deepEqual(requests,['../'+artifact.package,'https://api.atomgit.com'+api+'raw/'+artifact.package+'?ref=main']);
 for(const file of ['index.html','en/index.html']){
  const html=fs.readFileSync(path.join(__dirname,'..',file),'utf8');
  assert.ok(html.includes("connect-src 'self' https://api.atomgit.com"+api+" https://gitee.com"+api+";"));
 }
 console.log('PASS browser ZIP primary, verified AtomGit/Gitee parts, 429, missing, tampered, small ZIP and CSP');
})().catch(err=>{console.error(err);process.exitCode=1;});
