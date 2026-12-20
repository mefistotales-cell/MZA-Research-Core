# MZA Research Core

MZA’nın görev planlayıcısı, kanıta dayalı yanıt motoru, salt okunur araştırma API’si, Worker köprüsü ve PDF/OCR araması bu depoda geliştirilir.

## Çalıştırma

Python 3.12 ve Node.js ile depo kökünde:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
node --test integrations/mza-worker/agro-bridge.test.mjs
sh scripts/build-document-index.sh
python -m app.document_search search pilot-output buğday --verified-only
```

PDF okuma için Ubuntu paketleri `poppler-utils`, `tesseract-ocr`, `tesseract-ocr-tur` ve `tesseract-ocr-eng` gerekir. [Belge araması](docs/DOCUMENT_SEARCH.md) · [API ve Worker köprüsü](docs/MZA_READ_BRIDGE.md) · [Arşiv kopyası](docs/MZA_SNAPSHOT_OPERATIONS.md) · [Görevler](docs/MZA_TASKS.md).

## MZA modeli

Türkçe tarım ve hayvancılık modeli `mza_model/` klasöründedir: Lyra eğitim hattı (Apache-2.0), Türkçe tokenizer derlemi ve laboratuvar sunucusu kurulumu. Ayrıntı: [mza_model/README.md](mza_model/README.md). Çalışma kuralları: [AGENTS.md](AGENTS.md).

## Taşıma kaydı

Kaynaklar AgroEngine PR #116 (`a469419dd855dfe62877e04f8b0d7bc158c2966e`) ve #117 (`fd07b1e67ce6b1ff8526958899b6f1b1503f680c`). Ortak kod bağımlılıkları aynı sürümden alınmıştır. Gösterge örnekleri ile motor kataloğu bu depoya dahildir. AgroEngine’in genel veri toplama iş akışı yerine MZA’nın kendi indeks komutu ve CI testleri kullanılır. Araştırma arşivi API’ye ayrı, salt okunur bir kopya olarak sağlanır. Üretim verisi, kullanıcı oturumu ve gizli anahtarlar kurulum sırasında sağlanır.
