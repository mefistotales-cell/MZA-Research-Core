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
| `tools/agroengine_derlem.py` | AgroEngine hazinesinden ve belgelerinden lisans kapılı Türkçe alan derlemi: `agroengine.txt` (analiz, karşılaştırma, fizibilite, belge) ve `agroengine_seri.txt` (sayı serileri, son 5 dönem + Türkçe eğilim cümlesi) |
| `tools/veri_hazirla.py` | Derlem → Lyra ikili biçimi; önce alan metni (AgroEngine anlatımı 3 kez, seriler 1 kez, tarım), sonra genel Türkçe |
| `tools/ornek_uret.py` | Checkpoint'te doğrulama kaybı ve örnek Türkçe metin (eğitimi durdurmadan) |
| `tokenizer/spam_terimleri.txt` | Bahis, kumar, yetişkin içerik ve SEO spam süzgeci (FineWeb genelinin ~%6,5'ini eler) |
| `requirements.txt` | Eğitim hattı bağımlılıkları (API'den ayrı) |

## Ölçülen değerler

| Ölçüm | Değer | Ortam, tarih |
|---|---|---|
| `baby` (44,6M parametre, vocab 32.768, blok 1.024, batch 4) | 1.067 token/sn, tepe bellek 4,2 GB | 4 vCPU Xeon bulut konteyneri, GPU yok, 20.12.2026 |
| `baby`, batch 2, fp32 | **185 token/sn**, tepe 3,0 GB → 0,8B token ön eğitim ≈ 50 gün | Laboratuvar sunucusu: Xeon E5-4669 v3, 4 çekirdek, 3.915 MB RAM, GPU yok; 21.12.2026 (çalıştırma 50705963765) |
| `baby`, batch 1, fp32 | 169 token/sn, tepe 1,9 GB → ≈ 55 gün | aynı |
| `small` (110,9M), batch 1, fp32 | 69,7 token/sn, tepe 3,3 GB → 2,2B token ≈ 365 gün | aynı |
| Tarım süzgeci isabeti (elle, 20 belge) | ~15/20 tarım içerikli | FineWeb-2 tur_Latn, 20.12.2026 |
| MZA 32k tokenizer, görülmeyen Türkçe metin | 1,57 token/kelime; 1.024 token ≈ 4.856 karakter; tarım terimi 2,14 parça | Lyra İngilizce: 4,61 token/kelime, %28,75 bayt yedeği |

Lyra'nın kendi ölçümü (RTX 3060 Ti, 326M, 6,4B token): ~178 saat ön eğitim (`docs/architecture.md`).

Laboratuvar sunucusunda bf16 donanımı (AVX-512 BF16 / AMX) yoktur; ölçüm aracı bu durumda fp32 kullanır (bf16 taklidiyle `baby` ölçümü 16 dakikada bitmemişti). Sunucu tokenizer, veri hazırlığı, küçük duman eğitimi, değerlendirme ve CPU çıkarımı için yeterlidir; tam ön eğitim için GPU gerekir.

## Laboratuvar sunucusu (GitHub Actions)

`.github/workflows/mza-lab.yml`, elle başlatılır. Bu depoda şu sırlar gerekir: `MZA_LAB_HOST`, `MZA_LAB_PORT`, `MZA_LAB_USER`, `MZA_LAB_HOST_FINGERPRINT` ve kimlik için `MZA_LAB_SSH_KEY` ya da `MZA_LAB_PASSWORD`. Parmak izi eşleşmezse bağlanılmaz. Sıra: `kontrol` → `sifirla-liste` → `sifirla-uygula` → `kur` → `olc`. Hiçbir adım eğitim başlatmaz.

**Üretim koruması.** `sifirla-uygula` iki koşul ister: (1) onay olarak sunucunun hostname'i (`kontrol` çıktısındaki `hostname=`), (2) hiçbir üretim işareti olmaması: ≥12 GB bellek, etkin `agroengine-cycle` ya da `agroengine-mza-read`, son 12 saatte yazılmış `research.duckdb`. Biri varsa betik silmeden çıkar. Canlı AgroEngine sunucusu (24 GB) bu iş akışının hedefi değildir; adresi iş akışına yazılmaz.
