# MZA bağımsız okuma köprüsü
Ayrı feature/mza-core-foundation dalında. Mevcut API ve servisler değişmez.

Sunucuda, mevcut tek yazarın tamamlanmış ve kapatılmış DuckDB arşivinden oluşturduğu salt okunur snapshot kullanılır. Aktif yazılan dosyaya bağlanılmaz. Snapshot üretimi mevcut senkronizasyonun tamamlanması sonrasında doğrulanmış dosyanın atomik değiştirilmesiyle yapılmalıdır. Bu üretim henüz bağlanmadı.

Ortam: MZA_ARCHIVE_SNAPSHOT=doğrulanmış snapshot mutlak yolu; MZA_READ_TOKEN=ayrı rastgele en az 40 karakterli sır. Sırlar GitHub koduna yazılmaz.
Pilot başlatma: python -m uvicorn app.mza_read_api:app --host 127.0.0.1 --port 8788 --workers 1
GET /v1/status, /v1/engines, /v1/knowledge?q=sulama&limit=5. Her istekte X-MZA-Token gerekir. Durum kaydı geçmiş döngüye aittir, canlı sağlık ölçümü değildir. Arama sözcükseldir; bilimsel künye kesin bulgu değildir.
Worker bağlantısı sonraki adım: ayrı salt-okuma anahtarı, TLS ve erişim denetimli Cloudflare Tunnel; istemciye sır verilmez. Model çıktısı ve arşiv metni araç talimatı sayılmaz. URL ve araçlar sabit izin listesinde kalır. Canlı dağıtım henüz yapılmadı.
Test: python -m unittest discover -s tests -p test_mza_read_api.py
