# MZA Türkçe tokenizer raporu

- **Tarih:** 20 Aralık 2026
- **Önerilen:** `model/mza-tok-32k.model` (32.768 kimlik = 5 özel + 32.763 SentencePiece)
- **Yedek:** `model/mza-tok-16k.model`
- **Uyumluluk:** Lyra `data.py` → `Tokenizer` sınıfıyla uyumludur.
  - Kimlik 0–4: `<unk>`, `<bos>`, `<eos>`, `<|user|>`, `<|assistant|>`.
  - SentencePiece kimlikleri +5 kaydırılır.
  - Eğitimde `--vocab-size 32768` verilir.

## Derlem

| | Değer | Kaynak |
|---|---|---|
| Kaynak | HuggingFaceFW/fineweb-2, `tur_Latn` (30 parquet, 134,8 GB); lisans ODC-By 1.0 | HF API, 20.12.2026 |
| Örneklem | 397 satır grubu (~398 bin belge okundu), tohum 20261220 | `model/derlem_manifest.json` |
| Genel | 59.850 belge, 134,1 MB (belge başına en çok 4.000 karakter) | ölçüldü |
| Tarım | 5.602 belge, 16,8 MB; karışımda bayt payı %11,1 (üst sınır %15) | ölçüldü |
| Ayıklanan | 27 bozuk kodlama, 0 tam tekrar, 0 kısa belge | ölçüldü |
| Tarım süzgeci isabeti | Elle bakılan 20 belgeden ~15'i tarım içerikli | elle, 20.12.2026 |
| Değerlendirme | Ayrı `test` dosyasından 2.000 genel + 484 tarım belgesi; eğitimle ortak belge 0 | ölçüldü |

Derlem metni depoya konmadı (`AGENTS.md` madde 12). Yeniden üretim:

```
python tokenizer/prepare_corpus.py --out <klasör>
python tokenizer/train_tokenizer.py --derlem <klasör> --out <çıktı>
```

## Ayarlar

Lyra ile aynı: BPE, `byte_fallback`, `character_coverage=0.9995`, `max_sentencepiece_length=16`.

MZA farkları:
- `split_digits=True`: sayılar rakam rakam bölünür.
- `max_sentence_length=16384`: Türkçe harfler UTF-8'de 2 bayt tuttuğu için öntanımlı 4.192 bayt uzun belgeleri sessizce atlardı.

Eğitim süresi: 4 vCPU'da 7,8 sn (16k) ve 8,8 sn (32k).

## Sonuçlar (eğitimde görülmeyen metin)

Kaynak: `model/degerlendirme.json`, `tokenizer/evaluate_tokenizer.py`.

| Tokenizer | Sözlük | Genel: token/kelime | Genel: karakter/token | Bayt yedeği | 1.024 tokene sığan karakter | Tarım: token/kelime | Güçlü tarım terimi başına parça |
|---|---|---|---|---|---|---|---|
| **MZA 32k** | 32.763 | **1,569** | **4,742** | %0,44 | **4.856** | **1,558** | **2,138** |
| MZA 16k | 16.379 | 1,730 | 4,300 | %0,40 | 4.403 | 1,719 | 2,431 |
| Kumru-2B (Türkçe, VNGRS) | 50.176 | 1,597 | 4,660 | %0 | 4.772 | 1,614 | 2,633 |
| Qwen3 | 151.669 | 2,482 | 2,997 | %0 | 3.069 | 2,565 | 3,817 |
| Lyra (İngilizce) | 16.379 | 4,607 | 1,615 | **%28,75** | 1.654 | 4,796 | 6,651 |

**Örnek parçalamalar (MZA 32k):**
- `gübreleme`, `buzağı`, `hayvancılık`: tek parça.
- `Buğday|da ▁sarı ▁pas ▁hastalığına`
- `▁sığır|larında`

**Yorum:**
- MZA 32k, Kumru'nun yaklaşık yarısı büyüklükte bir sözlükle genel Türkçede aynı verimdedir; tarım terimlerinde daha iyidir.
- 1.024 tokenlık Lyra penceresine yaklaşık 4.900 karakter sığar. Lyra'nın İngilizce tokenizer'ıyla bu yaklaşık 1.650 karakterdi.
- Lyra tokenizer'ı Türkçe harfleri (ğ, ı, ü) bayt yedeğine düşürür. Bu, İngilizce Lyra ağırlıklarından devam edilmemesinin ölçülmüş gerekçesidir.

**Model boyutuna etkisi:** 32k sözlük, `medium` ön ayarında (n_embd 1024) gömme tablosunu 16k'ya göre ~16,8M parametre büyütür (ağırlık bağlı). Kelime başına %9 daha az token, aynı veriyle daha uzun bağlam ve daha kısa eğitim demektir.

## Bilinen sınırlar

- **Geri dönüş oranı 0,986:** SentencePiece'in öntanımlı `nmt_nfkc` normalleştirmesi fazla boşlukları siler ve bazı karakterleri NFKC ile değiştirir. Birebir geri dönüş gerekirse `normalization_rule_name=identity` ile yeniden eğitilir. Bu durumda tablo ve kod gibi biçimli metinlerde token sayısı artabilir; ölçülmedi.
- **Teknik terimler:** `evapotranspirasyon` gibi seyrek terimler hâlâ 7 parçadır. Tarım derleminin büyümesiyle (TAGEM CC lisanslı yayınlar) düzelmesi beklenir; ölçülmedi.
- **Süzgecin yanlış eşleşmeleri:** ~%25 yanlış eşleşme tokenizer için kabul edilebilir. SFT verisi için yeterli değildir; orada belge düzeyinde lisans ve konu denetimi yapılır.
- **Karşılaştırma tokenizer'ları:** Kumru ve Qwen3 değerlendirmede yalnız `tokenizer.json` dosyalarıyla kullanıldı. Model ağırlıkları indirilmedi.
