"""MZA tokenizer değerlendirmesi: eğitimde görülmeyen Türkçe metinde verimlilik.

Ölçütler (metin kümesi başına):
  - token_kelime: kelime başına token (düşük = daha verimli; Türkçe eklemeli dil)
  - karakter_token: token başına karakter (yüksek = daha verimli)
  - bayt_yedegi: bayt yedeğine düşen token oranı (<0x..>; yüksek = sözlük Türkçeyi kapsamıyor)
  - geri_donus: decode(encode(x)) == x oranı (NFKC normalleştirmesinden sonra)
  - 1.024 tokenlık pencereye sığan ortalama karakter (Lyra bağlamı)
Ayrıca tarım terimleri: güçlü terim başına ortalama parça sayısı.

SentencePiece .model ve Hugging Face tokenizer.json dosyalarını destekler.
"""
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_corpus import terimleri_yukle  # noqa: E402

KELIME = re.compile(r"\w+", re.UNICODE)
BAYT = re.compile(r"^<0x[0-9A-Fa-f]{2}>$")


class SP:
    def __init__(self, path):
        import sentencepiece as spm
        self.sp = spm.SentencePieceProcessor(model_file=str(path))
        self.boyut = len(self.sp)

    def parcala(self, text):
        return self.sp.encode(text, out_type=str)

    def geri(self, text):
        return self.sp.decode(self.sp.encode(text))


class HF:
    def __init__(self, path):
        from tokenizers import Tokenizer
        self.tk = Tokenizer.from_file(str(path))
        boyut = getattr(self.tk, "get_vocab_size", None)
        self.boyut = boyut() if boyut else len(self.tk.get_vocab())

    def parcala(self, text):
        return self.tk.encode(text, add_special_tokens=False).tokens

    def geri(self, text):
        return self.tk.decode(self.tk.encode(text, add_special_tokens=False).ids)


def yukle(path):
    return HF(path) if str(path).endswith(".json") else SP(path)


def olc(tok, satirlar):
    tok_say = kel = kar = bayt = esit = 0
    for s in satirlar:
        parca = tok.parcala(s)
        tok_say += len(parca)
        kel += len(KELIME.findall(s))
        kar += len(s)
        bayt += sum(1 for p in parca if BAYT.match(p))
        n = unicodedata.normalize("NFKC", s)
        esit += tok.geri(n).strip() == n.strip()
    return {
        "token_kelime": round(tok_say / max(kel, 1), 3),
        "karakter_token": round(kar / max(tok_say, 1), 3),
        "bayt_yedegi": round(bayt / max(tok_say, 1), 4),
        "geri_donus": round(esit / max(len(satirlar), 1), 4),
        "pencere_1024_karakter": round(1024 * kar / max(tok_say, 1)),
        "belge": len(satirlar),
    }


def terim_olc(tok, terimler):
    guclu = [t for t, g in terimler.items() if g]
    parcalar = {t: tok.parcala(" " + t) for t in guclu}
    ort = sum(len(p) for p in parcalar.values()) / len(parcalar)
    tek = sum(1 for t, p in parcalar.items() if len(p) == len(t.split()))
    ornek = {t: parcalar[t] for t in ["gübreleme", "evapotranspirasyon", "buzağı", "hayvancılık", "damla sulama"]
             if t in parcalar}
    return {"guclu_terim": len(guclu), "ortalama_parca": round(ort, 3),
            "kelime_basina_tek_parca": tek, "ornek": ornek}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--derlem", required=True, help="test_genel.txt ve test_tarim.txt klasörü")
    ap.add_argument("--tok", nargs="+", required=True, help="ad=yol (.model ya da tokenizer.json)")
    ap.add_argument("--json")
    args = ap.parse_args()
    d = Path(args.derlem)
    kumeler = {k: (d / f"test_{k}.txt").read_text(encoding="utf-8").splitlines() for k in ("genel", "tarim")}
    terimler = terimleri_yukle()
    sonuc = {}
    for spec in args.tok:
        ad, yol = spec.split("=", 1)
        tok = yukle(yol)
        sonuc[ad] = {"sozluk": tok.boyut, **{k: olc(tok, v) for k, v in kumeler.items()},
                     "terim": terim_olc(tok, terimler)}
        print(f"[ölçüldü] {ad}", file=sys.stderr)
    metin = json.dumps(sonuc, ensure_ascii=False, indent=1)
    print(metin)
    if args.json:
        Path(args.json).write_text(metin + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
