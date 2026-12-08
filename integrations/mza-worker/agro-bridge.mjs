// Fixed, read-only AgroEngine tools. Never forward user-supplied URLs.
export async function readAgroEngine(env, question, fetcher = fetch) {
  const q = question.trim();
  const match = /^(?:agroengine\s+)?(?:ara|araştır)\s*:\s*(.+)$/iu.exec(q);
  const status = /^(?:agroengine|mza)\s+(?:durum|son durum)$/iu.test(q);
  const engines = /^(?:agroengine|mza)\s+motorlar$/iu.test(q);
  if (!match && !status && !engines) return null;
  try {
    const base = new URL(env.MZA_BRIDGE_URL);
    if (base.protocol !== 'https:' || base.username || base.password || base.search || base.hash || base.pathname !== '/') throw Error('config');
    if (typeof env.MZA_READ_TOKEN !== 'string' || env.MZA_READ_TOKEN.length < 40) throw Error('config');
    const url = new URL(status ? '/v1/status' : engines ? '/v1/engines' : '/v1/knowledge', base);
    if (match) { url.searchParams.set('q', match[1].slice(0,160)); url.searchParams.set('limit','5'); }
    const headers = {'X-MZA-Token': env.MZA_READ_TOKEN, Accept:'application/json'};
    if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
      headers['CF-Access-Client-Id'] = env.CF_ACCESS_CLIENT_ID;
      headers['CF-Access-Client-Secret'] = env.CF_ACCESS_CLIENT_SECRET;
    }
    const res = await fetcher(url, {headers, redirect:'error', signal:AbortSignal.timeout(10000)});
    if (!res.ok || !res.headers.get('content-type')?.includes('application/json')) throw Error('bridge');
    const reader = res.body.getReader(); let total=0; const chunks=[];
    while(true) { const {done,value}=await reader.read(); if(done)break; total+=value.length;
      if(total>256000){await reader.cancel();throw Error('size');} chunks.push(value); }
    const data = JSON.parse(await new Blob(chunks).text());
    if (status) {
      const r=data.last_server_run, l=data.last_run;
      return 'Arşiv kopyası (canlı ölçüm değil). Bilgi sürümü: '+(data.knowledge_versions??'bilinmiyor')+
        '. Son sunucu döngüsü: '+(r ? r.at+' / '+r.status+' / '+(r.news_items??'?')+' haber' : 'kayıt yok')+
        '. Son araştırma kaydı: '+(l?.at??'kayıt yok');
    }
    if (engines) return 'Motor kaydı (canlı sağlık ölçümü değil):\n'+data.engines.map(e=>e.name+': '+e.status).join('\n').slice(0,4000);
    if(!Array.isArray(data.results)) throw Error('schema');
    if(!data.results.length) return 'Arşivde eşleşme bulunamadı. Bu, bilginin mevcut olmadığı anlamına gelmez.';
    return data.results.map(r=>{
      const p=r.payload||{};
      const title=String(p.title||p.name||r.key).slice(0,180);
      const detail=String(p.finding||p.description||'').slice(0,250);
      const sources=Array.isArray(r.sources)?r.sources.filter(s=>typeof s==='string'&&/^https?:\/\//.test(s)).slice(0,3).join(' , '):'';
      return title+' — '+r.recorded+' / '+r.origin+'\n'+detail+'\nKaynak: '+(sources||'dış kaynak yok');
    }).join('\n\n').slice(0,6000);
  } catch { return 'AgroEngine veri köprüsüne erişemedim. Gerçek veri olmadan sonuç uydurmayacağım.'; }
}
