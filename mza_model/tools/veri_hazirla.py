"""MZA ön eğitim verisi: derlem metnini MZA tokenizer'ıyla Lyra'nın ikili biçimine çevirir.

Girdi: tokenizer/prepare_corpus.py çıktısı (genel.txt, tarim.txt; satır başına bir belge).
Çıktı (train.py --data-dir): train_ids.bin, val_ids.bin (int32), meta.json, tok.model.
Maske dosyası yazılmaz (ön eğitim her konumda öğrenir; Lyra meta "masked": false).

Her belge <bos> ... <eos> ile sarılır. Doğrulama kümesi belge düzeyinde ayrılır:
her --val-her belgeden biri (Lyra VAL_EVERY ile aynı ilke) ve tarım belgeleri de aynı oranda.
--token-butcesi dolunca durur. Bellek sınırlıdır: tokenler parça parça diske yazılır.
"""
import argparse
import hashlib
import json
import random
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from data import N_SPECIAL, SPECIAL_TOKENS, Tokenizer

PARCA = 2_000_000  # bu kadar token birikince diske yazılır


class Yazici:
    def __init__(self, path):
        self.f = open(path, "wb")  # noqa: SIM115 — uzun ömürlü yazıcı; kapat() ile kapanır
        self.buf, self.n = [], 0

    def ekle(self, ids):
        self.buf.extend(ids)
        if len(self.buf) >= PARCA:
            self.bosalt()

    def bosalt(self):
        if self.buf:
            np.asarray(self.buf, dtype=np.int32).tofile(self.f)
            self.n += len(self.buf)
            self.buf.clear()

    def kapat(self):
        self.bosalt()
        self.f.close()


def belgeler(dosyalar, tohum):
    """(kaynak, metin) çiftleri. Alan metinleri (agroengine, tarim) önce ve tekrar sayısıyla, genel en son.
    train.py rastgele pencereden örneklediği için sıra eğitimi etkilemez; bütçe dolarken önce genel
    metin kesilir, alan metni korunur."""
    rnd = random.Random(tohum)
    for ad, yol, tekrar in dosyalar:
        with open(yol, encoding="utf-8") as f:
            satirlar = [s.rstrip("\n") for s in f if s.strip()]
        for _ in range(tekrar):
            rnd.shuffle(satirlar)
            for s in satirlar:
                yield ad, s


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--derlem", required=True, help="genel.txt ve tarim.txt klasörü")
    ap.add_argument("--tokenizer", default=str(HERE / "tokenizer/model/mza-tok-32k.model"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--token-butcesi", type=float, default=20e6)
    ap.add_argument("--val-her", type=int, default=200)
    ap.add_argument("--agroengine-tekrar", type=int, default=3,
                    help="AgroEngine Türkçe anlatım derlemi (agroengine.txt) kaç kez girer")
    ap.add_argument("--seri-tekrar", type=int, default=1, help="AgroEngine sayı serileri kaç kez girer")
    ap.add_argument("--tohum", type=int, default=20261221)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.tokenizer, out / "tok.model")
    tok = Tokenizer(out / "tok.model")
    bos, eos = SPECIAL_TOKENS["<bos>"], SPECIAL_TOKENS["<eos>"]
    d = Path(args.derlem)
    tekrar = {"agroengine": args.agroengine_tekrar, "agroengine_seri": args.seri_tekrar, "tarim": 1, "genel": 1}
    dosyalar = [(ad, d / f"{ad}.txt", tekrar[ad]) for ad in ("agroengine", "agroengine_seri", "tarim", "genel")
                if (d / f"{ad}.txt").exists() and tekrar[ad] > 0]
    if not dosyalar:
        raise SystemExit(f"{d} içinde agroengine.txt / tarim.txt / genel.txt yok")

    yz = {"train": Yazici(out / "train_ids.bin"), "val": Yazici(out / "val_ids.bin")}
    sayim = {ad: {"belge": 0, "train": 0, "val": 0, "tekrar": n} for ad, _, n in dosyalar}
    t0, butce = time.time(), int(args.token_butcesi)
    for i, (ad, metin) in enumerate(belgeler(dosyalar, args.tohum)):
        ids = [bos] + tok.encode(metin) + [eos]
        bolum = "val" if i % args.val_her == 0 else "train"
        yz[bolum].ekle(ids)
        sayim[ad]["belge"] += 1
        sayim[ad][bolum] += len(ids)
        if (i + 1) % 5000 == 0:
            print(f"  {i + 1} belge · train {yz['train'].n + len(yz['train'].buf):,} token "
                  f"· {time.time() - t0:.0f} sn", flush=True)
        if yz["train"].n + len(yz["train"].buf) >= butce:
            break
    for w in yz.values():
        w.kapat()

    meta = {
        "vocab_size": tok.vocab_size,
        "train_tokens": yz["train"].n,
        "val_tokens": yz["val"].n,
        "phase": "pretrain",
        "masked": False,
        "block_size_hint": 1024,
        "n_special": N_SPECIAL,
        "tokenizer": Path(args.tokenizer).name,
        "tokenizer_sha256": hashlib.sha256((out / "tok.model").read_bytes()).hexdigest(),
        "kaynaklar": sayim,
        "derlem": str(d),
        "lisans": "FineWeb-2 tur_Latn, ODC-By 1.0 (veri kümesi); ticari olmayan eğitim amaçlı (AGENTS.md madde 9)",
        "sure_sn": round(time.time() - t0, 1),
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("train_tokens", "val_tokens", "vocab_size", "kaynaklar", "sure_sn")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
