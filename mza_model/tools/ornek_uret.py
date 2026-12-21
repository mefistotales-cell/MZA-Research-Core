"""MZA checkpoint değerlendirmesi: doğrulama kaybı ve örnek Türkçe metin (eğitimi durdurmadan).

Checkpoint (best.pt / last.pt) mmap ile açılır; optimizer durumu belleğe alınmaz. Doğrulama kaybı
val_ids.bin üzerinde sabit tohumlu pencerelerle ölçülür (her çalıştırmada aynı metin). Örnekler
verilen Türkçe başlangıçlarla üretilir. Sonuç stdout'a ve --json dosyasına yazılır.

Model çıktısı kanıt değildir (AGENTS.md madde 14); örnekler yalnız eğitimin gidişini gösterir.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from data import Tokenizer
from model import GPT, GPTConfig, generate

BASLANGICLAR = [
    "Buğdayda azotlu gübreleme",
    "Çukurova'da mısır sulaması",
    "Süt sığırlarında rasyon",
    "Türkiye'de pamuk üretimi",
    "Domateste yaprak hastalıkları",
]


def yukle(ckpt_yolu):
    ck = torch.load(ckpt_yolu, map_location="cpu", mmap=True, weights_only=False)
    cfg = GPTConfig(**ck["cfg"])
    model = GPT(cfg)
    durum = {k.removeprefix("_orig_mod."): v for k, v in ck["model"].items()}
    model.load_state_dict(durum)
    model.eval()
    return model, cfg, {"step": ck.get("step"), "best_val": ck.get("best_val")}


@torch.no_grad()
def dogrulama_kaybi(model, val_yolu, blok, batch, n_batch, tohum=1234):
    ids = np.memmap(val_yolu, dtype=np.int32, mode="r")
    rng = np.random.RandomState(tohum)
    kayiplar = []
    for _ in range(n_batch):
        bas = rng.randint(0, len(ids) - blok - 1, size=(batch, 1)) + np.arange(blok)
        x = torch.from_numpy(ids[bas].astype(np.int64))
        y = torch.from_numpy(ids[bas + 1].astype(np.int64))
        logits, _ = model(x)
        kayiplar.append(F.cross_entropy(logits.view(-1, logits.size(-1)), y.view(-1)).item())
    return float(np.mean(kayiplar))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--data-dir", required=True, help="tok.model ve val_ids.bin klasörü")
    ap.add_argument("--blok", type=int, default=512)
    ap.add_argument("--batch", type=int, default=2)
    ap.add_argument("--val-batch", type=int, default=8)
    ap.add_argument("--uzunluk", type=int, default=60)
    ap.add_argument("--sicaklik", type=float, default=0.8)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--json")
    args = ap.parse_args()
    torch.set_num_threads(args.threads)
    torch.manual_seed(0)

    t0 = time.time()
    model, cfg, bilgi = yukle(args.ckpt)
    tok = Tokenizer(Path(args.data_dir) / "tok.model")
    blok = min(args.blok, cfg.block_size)
    kayip = dogrulama_kaybi(model, Path(args.data_dir) / "val_ids.bin", blok, args.batch, args.val_batch)
    ornekler = {}
    for bas in BASLANGICLAR:
        idx = torch.tensor([[1] + tok.encode(bas)], dtype=torch.long)  # 1 = <bos>
        yeni = []
        for t in generate(model, idx, args.uzunluk, temperature=args.sicaklik, top_k=args.top_k,
                          repetition_penalty=1.2):
            if t == 2:  # <eos>
                break
            yeni.append(t)
        ornekler[bas] = bas + tok.decode(yeni)
    sonuc = {
        "checkpoint": str(args.ckpt), "adim": bilgi["step"], "egitimdeki_en_iyi_val": bilgi["best_val"],
        "dogrulama_kaybi": round(kayip, 4), "perplexity": round(math.exp(kayip), 1),
        "dogrulama": f"{args.val_batch} x {args.batch} pencere x {blok} token, tohum 1234",
        "ornekler": ornekler, "sure_sn": round(time.time() - t0, 1),
        "not": "Model çıktısı kanıt değildir; örnekler yalnız eğitimin gidişini gösterir.",
    }
    metin = json.dumps(sonuc, ensure_ascii=False, indent=1)
    print(metin)
    if args.json:
        Path(args.json).write_text(metin + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
