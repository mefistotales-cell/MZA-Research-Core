# MZA belge araması

`app.document_search` her araştırma döngüsünde kaynaklı göstergeleri, web önizlemelerini, bilimsel künyeleri ve varsa PDF tablo denetimlerini yerel SQLite FTS5 indeksinde birleştirir. İndeks tamamlanınca atomik olarak değiştirilir. CI çıktısı `document-search.sqlite` dosyasıdır. MZA tüketicisi kayıt kimliğini, kanıt durumunu, özgün adresi, dönem/birim alanlarını ve kaynaktaki konumu okur. Ortak arşive yazmaz. Örneğin:

```sh
python -m app.document_search build pilot-output
python -m app.document_search search pilot-output 'buğday' --verified-only
```

Kelime araması model gerektirmez. Boş liste, aranan sözcüklerle kullanılabilir kayıt bulunamadığını bildirir. `metadata` yalnızca künyeyi, `excerpt` çıkarılmış önizlemeyi, `unread` okunamayan içeriği belirtir. `verified` kaynak konumlu ve doğrulanmış sayısal gözlemdir. Tablo uyuşmazlıkları ayrıca görünür.

Yetkili olarak edinilmiş yerel bir PDF için `python -m app.document_pages DOSYA.pdf KAYNAK_URL pilot-output --start 1 --count 10` çalıştırılır, ardından indeks yeniden kurulur. Poppler ve Tesseract ile seçilen sayfalar sırayla okunur. Taranmış Türkçe sayfalar için `tur` ve `eng` dil paketleri gerekir. Her kayıtta belge sürümü, sayfa numarası, kesilme bilgisi ve okuma yöntemi vardır. OCR metni doğrulanmış veri sayılmaz. PDF indirme ve erişim izinleri mevcut kaynak edinme katmanına aittir. Worker bağlantısı ve anlamsal arama ayrı entegrasyon adımlarıdır.
