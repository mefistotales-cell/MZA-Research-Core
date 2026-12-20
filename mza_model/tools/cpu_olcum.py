"""MZA: CPU eğitim hızı ölçümü (eğitim değildir).

Lyra mimarisinde (model.py) rastgele başlatılmış bir modelle rastgele token
dizileri üzerinde birkaç ileri+geri adım koşar; saniyedeki token sayısını ve
tepe belleği ölçer. Veri indirmez, dosya yazmaz (yalnız --json ile istenen
yere sonuç). Ölçülen hızdan Lyra ön ayarlarının tam ön eğitim süresi
6·N·D kuralıyla değil, doğrudan ölçülen token/sn ile tahmin edilir.

Örnek: python tools/cpu_olcum.py --preset baby --vocab 32768 --adim 6
"""
import argparse
import json
import os
import platform
import resource
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from model import GPT, GPTConfig, PRESETS  # noqa: E402

# Ön ayar başına hedef token bütçesi (≈20 token/parametre).
HEDEF_TOKEN = {"baby": 0.8e9, "small": 2.2e9, "medium": 6.4e9, "large": 15e9}


def tepe_bellek_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux: KB


def olc(preset, vocab, blok, batch, adim, isinma, threads):
    torch.manual_seed(0)
    if threads:
        torch.set_num_threads(threads)
    cfg = GPTConfig(vocab_size=vocab, block_size=blok, **PRESETS[preset])
    model = GPT(cfg)
    model.train()
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4, betas=(0.9, 0.95), weight_decay=0.1)
    x = torch.randint(0, vocab, (batch, blok))
    y = torch.randint(0, vocab, (batch, blok))
    sureler = []
    for i in range(isinma + adim):
        t0 = time.perf_counter()
        with torch.autocast("cpu", dtype=torch.bfloat16):
            _, loss = model(x, y)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        if i >= isinma:
            sureler.append(time.perf_counter() - t0)
    sureler.sort()
    orta = sureler[len(sureler) // 2]
    tok_sn = batch * blok / orta
    hedef = HEDEF_TOKEN.get(preset)
    return {
        "preset": preset,
        "parametre": model.num_params(),
        "vocab": vocab,
        "blok": blok,
        "batch": batch,
        "adim": adim,
        "adim_sn_medyan": round(orta, 3),
        "token_sn": round(tok_sn, 1),
        "tepe_bellek_mb": round(tepe_bellek_mb(), 1),
        "hedef_token": hedef,
        "tahmini_tam_on_egitim_gun": round(hedef / tok_sn / 86400, 1) if hedef else None,
        "kayip_ilk": round(float(loss.detach()), 3),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--preset", choices=list(PRESETS), default="baby")
    ap.add_argument("--vocab", type=int, default=32768)
    ap.add_argument("--blok", type=int, default=1024)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--adim", type=int, default=6)
    ap.add_argument("--isinma", type=int, default=2)
    ap.add_argument("--threads", type=int, default=0, help="0 = torch öntanımı")
    ap.add_argument("--json", help="sonucu bu dosyaya yaz")
    args = ap.parse_args()

    sonuc = {
        "makine": {
            "platform": platform.platform(),
            "islemci": platform.processor() or platform.machine(),
            "nproc": os.cpu_count(),
            "torch": torch.__version__,
            "torch_threads": torch.get_num_threads() if not args.threads else args.threads,
            "cuda": torch.cuda.is_available(),
        },
        "olcum": olc(args.preset, args.vocab, args.blok, args.batch, args.adim, args.isinma, args.threads),
        "not": "Rastgele veriyle hız ölçümü; kayıp anlamlı değildir. Süre tahmini ölçülen token/sn'den türetilmiştir.",
    }
    metin = json.dumps(sonuc, ensure_ascii=False, indent=1)
    print(metin)
    if args.json:
        Path(args.json).write_text(metin + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
