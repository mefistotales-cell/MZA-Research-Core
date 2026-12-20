"""MZA Türkçe tokenizer eğitimi (SentencePiece BPE, Lyra ile uyumlu).

Girdi: prepare_corpus.py çıktısı (genel.txt, tarim.txt). Tarım metni bayt payı
--tarim-pay ile sınırlanır (öntanım %15); fazlası alınmaz, eksikse olduğu gibi kalır.

Ayarlar Lyra'nın data.py → train_tokenizer() ile aynıdır (BPE, byte_fallback,
character_coverage 0.9995, max_sentencepiece_length 16, 5 özel kimlik ayrılır),
iki MZA farkıyla:
  - split_digits=True: sayılar rakam rakam bölünür (verim, fiyat, oran tutarlılığı)
  - max_sentence_length=16384 bayt: Türkçe harfler UTF-8'de 2 bayttır; 4.000
    karakterlik belge, SentencePiece öntanımı 4.192 baytı aşar ve sessizce atlanırdı.

Çıktı: <out>/mza-tok-<boyut>.model / .vocab ve egitim.json. Kimlik düzeni
Lyra'nın Tokenizer sınıfıyla aynıdır (0–4 özel, SentencePiece kimlikleri +5).
"""
import argparse
import json
import os
import random
import time
from pathlib import Path

N_SPECIAL = 5  # <unk>, <bos>, <eos>, <|user|>, <|assistant|> (data.py SPECIAL_TOKENS)


def karisim_yaz(genel, tarim, hedef, pay, tohum):
    rnd = random.Random(tohum)
    g = Path(genel).read_text(encoding="utf-8").splitlines()
    t = Path(tarim).read_text(encoding="utf-8").splitlines()
    genel_bayt = sum(len(x.encode("utf-8")) + 1 for x in g)
    # pay = tarım / (genel + tarım) → tarım üst sınırı
    tarim_ust = int(genel_bayt * pay / (1 - pay))
    rnd.shuffle(t)
    secilen, bayt = [], 0
    for x in t:
        b = len(x.encode("utf-8")) + 1
        if bayt + b > tarim_ust:
            break
        secilen.append(x)
        bayt += b
    satirlar = g + secilen
    rnd.shuffle(satirlar)
    Path(hedef).write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    return {"genel_belge": len(g), "genel_bayt": genel_bayt, "tarim_belge": len(secilen),
            "tarim_bayt": bayt, "tarim_pay": round(bayt / (genel_bayt + bayt), 4)}


def egit(girdi, out, vocab):
    import sentencepiece as spm
    prefix = str(Path(out) / f"mza-tok-{vocab // 1024}k")
    t0 = time.time()
    spm.SentencePieceTrainer.train(
        input=str(girdi),
        model_prefix=prefix,
        vocab_size=vocab - N_SPECIAL,
        model_type="bpe",
        character_coverage=0.9995,
        byte_fallback=True,
        input_sentence_size=2_000_000,
        shuffle_input_sentence=True,
        num_threads=os.cpu_count() or 4,
        max_sentencepiece_length=16,
        max_sentence_length=16384,
        split_digits=True,
        minloglevel=1,
    )
    return {"vocab": vocab, "model": prefix + ".model", "sure_sn": round(time.time() - t0, 1),
            "model_bayt": Path(prefix + ".model").stat().st_size}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--derlem", required=True, help="prepare_corpus.py çıktı klasörü")
    ap.add_argument("--out", required=True)
    ap.add_argument("--vocab", type=int, nargs="+", default=[16384, 32768])
    ap.add_argument("--tarim-pay", type=float, default=0.15)
    ap.add_argument("--tohum", type=int, default=20261220)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    derlem = Path(args.derlem)
    girdi = out / "karisim.txt"
    kayit = {"karisim": karisim_yaz(derlem / "genel.txt", derlem / "tarim.txt", girdi, args.tarim_pay, args.tohum),
             "modeller": []}
    for v in args.vocab:
        print(f"[tok] vocab {v} eğitiliyor...", flush=True)
        kayit["modeller"].append(egit(girdi, out, v))
    manifest = derlem / "manifest.json"
    if manifest.exists():
        kayit["derlem_manifest"] = json.loads(manifest.read_text(encoding="utf-8"))
        kayit["derlem_manifest"].pop("satir_gruplari", None)
    girdi.unlink()
    (out / "egitim.json").write_text(json.dumps(kayit, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in kayit.items() if k != "derlem_manifest"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
