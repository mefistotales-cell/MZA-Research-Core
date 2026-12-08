# MZA Core — AgroEngine merkezi zekâsı

MZA ayrı bir araştırma sistemi değil, mevcut AgroEngine motorlarının merkezi yönetim katmanıdır. Cloudflare mza-core Worker iletişim arayüzü olarak kalır. Sunucu 4 CPU / 4 GB RAM; GPU ve ücretli yeni hizmet zorunluluğu yok.

## İlk pilot
- app/mza_core.py mevcut master_orchestrator ve engine_registry modüllerini kullanır.
- Salt danışmanlık modu; motor kaydı, hazır görevler, engeller ve insan onayı kapıları.
- Henüz canlı çalıştırıcı, Worker bağlantısı veya model entegrasyonu yok.
- Mevcut kuyruk, DuckDB, data dalı ve tek yazar düzeni korunur.
- Grafik/görsel üretimi eklenmez; mevcut özellikler değiştirilmez.

## Sonraki kapılar
1. Gerçek pilot verisinden motor/kanıt katkılarını MZA'ya salt okunur sun.
2. Mevcut model_router üzerinden kaynaklı plan üret; model yoksa deterministik akış.
3. Sınırlı, doğrulanmış araç kayıtları ile mevcut analysis_queue entegrasyonu; idempotency, süre/kota sınırı, denetim.
4. Worker için ayrı kapsamlı kimlik doğrulama ve yalnızca izinli API; kişisel D1 hafızası araştırma hazinesinden ayrı.
5. Belge/anlamsal arama ve bilgi ilişkileri ölçülen ihtiyaçla; LangGraph yalnızca mevcut orkestrasyonun yetersizliği ölçülürse.
6. Gölge modunda gerçek veri karşılaştırması, RAM/CPU ölçümü, hata enjeksiyonu, geri dönüş; editör onayıyla kademeli geçiş.

Web ve belge içeriği güvenilmeyen veri olarak işlenir; araç talimatı değildir. MZA canlı yayın, kod değişikliği, yetki genişletme veya harcama yapamaz. Bilgi kaynak, tarih, doğrulama statüsü ve kökenle saklanır. Model çıktısı kanıt değildir. 14 Aralık pilot kapısı korunur.
