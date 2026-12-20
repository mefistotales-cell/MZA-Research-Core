# MZA modeli (Türkçe tarım ve hayvancılık)

MZA, Lyra'nın Apache-2.0 lisanslı eğitim hattı üzerine kurulan, Türkçe veriyle sıfırdan eğitilen küçük bir dil modelidir. Ticari değildir, eğitim amaçlıdır (`AGENTS.md` madde 9). Atıf: `NOTICE`.

| Klasör / dosya | İş |
|---|---|
| `model.py`, `data.py`, `train.py`, `instruct.py`, `sft_data.py`, `chat.py`, `generate.py` | Lyra eğitim hattı (içe aktarıldığı gibi; `UPSTREAM_README.md`, `docs/architecture.md`) |
| `tokenizer/prepare_corpus.py` | FineWeb-2 Türkçe örneklemi (genel + tarım süzgeci), ayrı test metni, manifest |
| `tokenizer/tarim_terimleri.txt` | Tarım süzgeci terimleri (güçlü / zayıf) |
| `tokenizer/train_tokenizer.py`, `tokenizer/evaluate_tokenizer.py` | SentencePiece eğitimi (Lyra ayarları + `split_digits`) ve verimlilik ölçümü |
| `tokenizer/model/` | **MZA tokenizer'ı**: `mza-tok-32k.model` (önerilen), `mza-tok-16k.model`, eğitim ve değerlendirme kayıtları. Rapor: `tokenizer/TOKENIZER_RAPORU.md` |
| `tools/cpu_olcum.py` | CPU eğitim hızı ölçümü (rastgele veri; eğitim değil) |
| `kurulum/eski_sunucu_kur.sh` | Laboratuvar sunucusu: `kontrol`, `sifirla-liste`, `sifirla-uygula`, `kur`, `olc` |
| `requirements.txt` | Eğitim hattı bağımlılıkları (API'den ayrı) |

## Ölçülen değerler

| Ölçüm | Değer | Ortam, tarih |
|---|---|---|
| `baby` (44,6M parametre, vocab 32.768, blok 1.024, batch 4) | 1.067 token/sn, tepe bellek 4,2 GB | 4 vCPU Xeon bulut konteyneri, GPU yok, 20.12.2026 |
| Tarım süzgeci isabeti (elle, 20 belge) | ~15/20 tarım içerikli | FineWeb-2 tur_Latn, 20.12.2026 |
| MZA 32k tokenizer, görülmeyen Türkçe metin | 1,57 token/kelime; 1.024 token ≈ 4.856 karakter; tarım terimi 2,14 parça | Lyra İngilizce: 4,61 token/kelime, %28,75 bayt yedeği |

Lyra'nın kendi ölçümü (RTX 3060 Ti, 326M, 6,4B token): ~178 saat ön eğitim (`docs/architecture.md`).

## Laboratuvar sunucusu (GitHub Actions)

`.github/workflows/mza-lab.yml`, elle başlatılır. Bu depoda şu sırlar gerekir: `MZA_LAB_HOST`, `MZA_LAB_PORT`, `MZA_LAB_USER`, `MZA_LAB_HOST_FINGERPRINT` ve kimlik için `MZA_LAB_SSH_KEY` ya da `MZA_LAB_PASSWORD`. Parmak izi eşleşmezse bağlanılmaz. Sıra: `kontrol` → `sifirla-liste` → `sifirla-uygula` → `kur` → `olc`. Hiçbir adım eğitim başlatmaz.

**Üretim koruması.** `sifirla-uygula` iki koşul ister: (1) onay olarak sunucunun hostname'i (`kontrol` çıktısındaki `hostname=`), (2) hiçbir üretim işareti olmaması: ≥12 GB bellek, etkin `agroengine-cycle` ya da `agroengine-mza-read`, son 12 saatte yazılmış `research.duckdb`. Biri varsa betik silmeden çıkar. Canlı AgroEngine sunucusu (24 GB) bu iş akışının hedefi değildir; adresi iş akışına yazılmaz.
