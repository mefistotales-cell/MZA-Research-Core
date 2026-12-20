# MZA modeli (Türkçe tarım ve hayvancılık)

MZA, Lyra'nın Apache-2.0 lisanslı eğitim hattı üzerine kurulan, Türkçe veriyle sıfırdan eğitilen küçük bir dil modelidir. Ticari değildir, eğitim amaçlıdır (`AGENTS.md` madde 9). Atıf: `NOTICE`.

| Klasör / dosya | İş |
|---|---|
| `model.py`, `data.py`, `train.py`, `instruct.py`, `sft_data.py`, `chat.py`, `generate.py` | Lyra eğitim hattı (içe aktarıldığı gibi; `UPSTREAM_README.md`, `docs/architecture.md`) |
| `tokenizer/prepare_corpus.py` | FineWeb-2 Türkçe örneklemi (genel + tarım süzgeci), ayrı test metni, manifest |
| `tokenizer/tarim_terimleri.txt` | Tarım süzgeci terimleri (güçlü / zayıf) |
| `tools/cpu_olcum.py` | CPU eğitim hızı ölçümü (rastgele veri; eğitim değil) |
| `kurulum/eski_sunucu_kur.sh` | Laboratuvar sunucusu: `kontrol`, `sifirla-liste`, `sifirla-uygula`, `kur`, `olc` |
| `requirements.txt` | Eğitim hattı bağımlılıkları (API'den ayrı) |

## Ölçülen değerler

| Ölçüm | Değer | Ortam, tarih |
|---|---|---|
| `baby` (44,6M parametre, vocab 32.768, blok 1.024, batch 4) | 1.067 token/sn, tepe bellek 4,2 GB | 4 vCPU Xeon bulut konteyneri, GPU yok, 20.12.2026 |
| Tarım süzgeci isabeti (elle, 20 belge) | ~15/20 tarım içerikli | FineWeb-2 tur_Latn, 20.12.2026 |

Lyra'nın kendi ölçümü (RTX 3060 Ti, 326M, 6,4B token): ~178 saat ön eğitim (`docs/architecture.md`).

## Laboratuvar sunucusu (GitHub Actions)

`.github/workflows/mza-lab.yml`, elle başlatılır. Bu depoda şu sırlar gerekir: `MZA_LAB_HOST`, `MZA_LAB_PORT`, `MZA_LAB_USER`, `MZA_LAB_SSH_KEY`, `MZA_LAB_HOST_FINGERPRINT`. Parmak izi eşleşmezse bağlanılmaz. Sıra: `kontrol` → `sifirla-liste` → `sifirla-uygula` → `kur` → `olc`. Hiçbir adım eğitim başlatmaz.
