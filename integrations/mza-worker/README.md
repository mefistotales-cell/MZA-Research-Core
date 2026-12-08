# MZA Worker bridge pilot
Import readAgroEngine from ./agro-bridge.mjs into existing Worker. After owner authentication and question validation, before AI quota reservation, call await readAgroEngine(env,q). If non-null, persist returned answer using existing D1 turns logic and return normal chat response. Do not send retrieved raw text to a model as instructions.
Secrets: MZA_READ_TOKEN, optional paired Cloudflare Access service token; MZA_BRIDGE_URL is fixed HTTPS origin. No browser secret exposure.
Commands: MZA durum, MZA motorlar, ara: sulama.
Local test: node --test integrations/mza-worker/agro-bridge.test.mjs
Existing Worker deployment and snapshot setup are still required. No main/data change.
