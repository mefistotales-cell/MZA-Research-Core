import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readAgroEngine} from './agro-bridge.mjs';
const env={MZA_BRIDGE_URL:'https://bridge.example.org/',MZA_READ_TOKEN:'x'.repeat(40)};
test('fixed URL, authenticated source retrieval',async()=>{
 const result=await readAgroEngine(env,'ara: sulama',async(url,opts)=>{
  assert.equal(url.pathname,'/v1/knowledge');assert.equal(url.searchParams.get('q'),'sulama');assert.equal(opts.headers['X-MZA-Token'],env.MZA_READ_TOKEN);assert.equal(opts.redirect,'error');
  return Response.json({results:[{payload:{title:'Damla sulama'},sources:['https://example.org'],recorded:'2026-12-07',origin:'test'}]});
 });
 assert.match(result,/Damla sulama/);assert.match(result,/https:\/\/example.org/);
});
test('missing bridge and ordinary chat',async()=>{
 assert.equal(await readAgroEngine({},'merhaba'),null);
 assert.match(await readAgroEngine({},'MZA durum'),/erişemedim/);
});
test('upstream failure',async()=>assert.match(await readAgroEngine(env,'MZA durum',async()=>new Response('',{status:503})),/erişemedim/));
test('snapshot status explicitly not live',async()=>assert.match(await readAgroEngine(env,'MZA durum',async()=>Response.json({knowledge_versions:17})),/canlı ölçüm değil/));
