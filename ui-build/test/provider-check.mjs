import test from 'node:test';
import assert from 'node:assert/strict';
import {createApiProvider} from '../src/workspace/provider.js';

test('same-origin cookie auth, no cache, no stored bearer token', async () => {
  const calls=[];
  const api=createApiProvider(async (...args) => {calls.push(args);return {ok:true,json:async()=>({user:'analyst',token:'must-not-store'})};});
  await api.login('analyst','invented-password');await api.session();await api.logout();
  assert.deepEqual(calls.map(c=>c[0]),['/api/login','/api/session','/api/logout']);
  for(const [,options] of calls){assert.equal(options.credentials,'same-origin');assert.equal(options.cache,'no-store');assert.equal(options.headers?.Authorization,undefined);}
});
test('snapshot binding and pagination query are explicit',async () => {
  let url;
  const api=createApiProvider(async u => {url=u;return {ok:true,json:async()=>({snapshot_id:'s1',items:[],next_cursor:'next'})};});
  const result=await api.mappings('s1','a+b','cursor');
  assert.equal(result.next_cursor,'next');
  assert.equal(new URL(url,'http://localhost').searchParams.get('q'),'a+b');
  assert.match(url,/snapshot=s1/);assert.match(url,/cursor=cursor/);assert.match(url,/limit=50/);
});
test('all detail routes carry and validate the same snapshot',async () => {
  const urls=[];
  const api=createApiProvider(async url => {urls.push(url);return {ok:true,json:async()=>url.includes('mapping-source')?{graph:{snapshot_id:'s'}}:{snapshot_id:'s'}};});
  for(const name of ['graph','source','operation','expression','evidence'])await api[name]('s',1);
  assert.equal(urls.length,5);assert.ok(urls.every(url=>url.includes('snapshot=s')));
});
test('mismatched and missing response snapshots are rejected',async () => {
  for(const body of [{snapshot_id:'other'},{}]){
    const api=createApiProvider(async()=>({ok:true,json:async()=>body}));
    await assert.rejects(api.graph('expected',1),e=>e.status===409);
  }
});
test('safe fixed errors never render server text or fall back to samples',async () => {
  for(const status of [401,403,404,409,422,500]){
    const api=createApiProvider(async()=>({ok:false,status,json:async()=>{throw Error('must not read error body');}}));
    await assert.rejects(api.graph('s',1),e=>e.status===status && !e.message.includes('must not'));
  }
});
test('network failure is recoverable; cancellation remains cancellation',async () => {
  await assert.rejects(createApiProvider(async()=>{throw Error('secret');}).snapshot(),e=>e.status===0&&!e.message.includes('secret'));
  const error=new Error('aborted');error.name='AbortError';
  await assert.rejects(createApiProvider(async()=>{throw error;}).snapshot(),e=>e===error);
});
test('malformed JSON cannot leak response text through an error',async()=>{
  const api=createApiProvider(async()=>({ok:true,json:async()=>{throw Error('protected-response-canary');}}));
  await assert.rejects(api.snapshot(),e=>e.status===0&&!e.message.includes('canary'));
});
test('all browsing and context reads bind and validate snapshot ids',async()=>{
  const urls=[];
  const api=createApiProvider(async url=>{urls.push(url);return{ok:true,json:async()=>({snapshot_id:'s'})};});
  await api.contexts('s');await api.physical('s',10,'DEV');await api.merges('s','PRD');
  await api.packages('s');await api.workflow('s',1);await api.inventory('s');
  await api.objects('s','procedure','','');await api.tables('s','','');await api.columns('s','ODS.SRC','');
  await api.lineage('s','ODS.SRC','downstream',3,false);await api.lineage('s','ODS.SRC.ID','upstream',1,true);
  await api.hierarchy('s','','');await api.quality('s','');
  assert.equal(urls.length,13);assert.ok(urls.every(url=>url.includes('snapshot=s')));
});
