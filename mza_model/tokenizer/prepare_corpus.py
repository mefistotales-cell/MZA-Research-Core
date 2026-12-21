"""MZA tokenizer derlemi: FineWeb-2 Türkçe (tur_Latn) örneklemi.

Parquet dosyalarının tamamı indirilmez; rastgele seçilen satır grupları HTTP
aralık okumasıyla alınır. İki havuz üretilir:

- genel: her satır grubundan rastgele belgeler (genel Türkçe)
- tarim: aynı satır gruplarında tarım/hayvancılık terimlerinden en az
  --tarim-esik farklı terim geçen belgeler (alan sözcük dağarı için ek ağırlık)

Ayrıca ayrı `test` dosyasından eğitimde görülmeyen değerlendirme metni çıkarılır.

Kaynak: HuggingFaceFW/fineweb-2, lisans ODC-By 1.0 (veri kümesi). Belgelerin
kendisi web içeriğidir; FineWeb-2 kullanım koşulları geçerlidir. Çıktı metin
dosyaları depoya konmaz; yalnız `manifest.json` (seçilen satır grupları,
tohum, sayımlar) yeniden üretim için tutulur.
"""
import argparse
import hashlib
import json
import random
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path

BASE = "https://huggingface.co/datasets/HuggingFaceFW/fineweb-2/resolve/main/data/tur_Latn"
# Dosya adları HF API ağacından okundu (20.12.2026): 5 grup × 6 parça = 30 dosya, 134,8 GB.
TRAIN_FILES = [f"train/{g:03d}_{i:05d}.parquet" for g in range(5) for i in range(6)]
TEST_FILE = "test/000_00000.parquet"

HERE = Path(__file__).resolve().parent
TERIM_DOSYASI = HERE / "tarim_terimleri.txt"
SPAM_DOSYASI = HERE / "spam_terimleri.txt"

# Bozuk kodlama (UTF-8'in Latin-1 diye okunması) izleri.
MOJIBAKE = re.compile(r"Ã[\x80-\xbf§¶¼ü]|Ä±|Ä°|Å[Ÿž]|Ä[Ÿž]|â€")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def tr_lower(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


def terimleri_yukle(path=TERIM_DOSYASI):
    """{terim: güçlü_mü}. "~" ile başlayan satırlar zayıf terimdir."""
    terimler = {}
    for satir in Path(path).read_text(encoding="utf-8").splitlines():
        satir = satir.strip()
        if not satir or satir.startswith("#"):
            continue
        zayif = satir.startswith("~")
        terimler[tr_lower(satir.lstrip("~").strip())] = not zayif
    return terimler


def spam_yukle(path=SPAM_DOSYASI):
    """(güçlü, zayıf) terim kümeleri; "!" ile başlayan güçlüdür."""
    guclu, zayif = set(), set()
    if Path(path).exists():
        for satir in Path(path).read_text(encoding="utf-8").splitlines():
            satir = satir.strip()
            if satir and not satir.startswith("#"):
                (guclu if satir.startswith("!") else zayif).add(tr_lower(satir.lstrip("!").strip()))
    return guclu, zayif


def spam_mi(text, desen, guclu, zayif, zayif_esik=3):
    """Belgenin TAMAMINDA arar (enjekte spam çoğu zaman sayfa sonundadır). Eşleşen terimleri döner."""
    if desen is None:
        return set()
    bulunan = {m.group(1) for m in desen.finditer(tr_lower(text))}
    g = bulunan & guclu
    if g:
        return g
    z = bulunan & zayif
    return z if len(z) >= zayif_esik else set()


def terim_deseni(terimler):
    # Sözcük başında eşleşir; Türkçe ekler serbest kalır (buğday, buğdayda, buğdayın).
    kacis = sorted((re.escape(t) for t in terimler), key=len, reverse=True)
    return re.compile(r"(?<![\wçğıöşü])(" + "|".join(kacis) + r")", re.IGNORECASE)


def temizle(text):
    """NFC, denetim karakterlerini atar; bozuk kodlamalı belgede None döner."""
    text = unicodedata.normalize("NFC", text or "")
    text = CONTROL.sub(" ", text)
    if len(MOJIBAKE.findall(text)) > 3:
        return None
    return text.strip()


def tarim_isabeti(text, desen, terimler):
    """(farklı terim sayısı, farklı güçlü terim sayısı)."""
    bulunan = {m.group(1) for m in desen.finditer(tr_lower(text))}
    return len(bulunan), sum(1 for t in bulunan if terimler.get(t))


def tarim_mi(text, desen, terimler, esik, guclu_esik):
    toplam, guclu = tarim_isabeti(text, desen, terimler)
    return toplam >= esik and guclu >= guclu_esik


def tekrarla(is_, aciklama, deneme_sayisi=6):
    """Ağ hatasında artan bekleme (1, 2, 4, ... sn); son denemede hatayı yükseltir."""
    for deneme in range(deneme_sayisi):
        try:
            return is_()
        except Exception as e:
            if deneme == deneme_sayisi - 1:
                raise
            bekle = 2 ** deneme
            print(f"  [tekrar] {aciklama}: {type(e).__name__}; {bekle} sn")
            time.sleep(bekle)


def satir_grubu_oku(fs, url, rg):
    import pyarrow.parquet as pq

    def oku():
        with fs.open(url, block_size=2 ** 21) as f:
            tablo = pq.ParquetFile(f).read_row_group(rg, columns=["text", "id"])
        return tablo.column("text").to_pylist(), tablo.column("id").to_pylist()
    return tekrarla(oku, f"{url} rg={rg}")


def satir_grubu_sayisi(fs, url):
    import pyarrow.parquet as pq

    def oku():
        with fs.open(url, block_size=2 ** 20) as f:
            return pq.ParquetFile(f).metadata.num_row_groups
    return tekrarla(oku, url)


def yaz(f, text, max_chars):
    f.write(text[:max_chars].replace("\n", " ").replace("\r", " ") + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="çıktı klasörü (depo dışında)")
    ap.add_argument("--satir-grubu", type=int, default=400, help="okunacak satır grubu sayısı")
    ap.add_argument("--genel-rg-basina", type=int, default=150)
    ap.add_argument("--tarim-esik", type=int, default=3, help="belgede en az bu kadar farklı terim")
    ap.add_argument("--guclu-esik", type=int, default=2, help="bunların en az bu kadarı güçlü terim")
    ap.add_argument("--max-chars", type=int, default=4000, help="belge başına üst sınır (Lyra ile aynı)")
    ap.add_argument("--min-chars", type=int, default=200)
    ap.add_argument("--test-genel", type=int, default=2000)
    ap.add_argument("--test-tarim", type=int, default=500)
    ap.add_argument("--tohum", type=int, default=20261220)
    args = ap.parse_args()

    import fsspec
    fs = fsspec.filesystem("https", client_kwargs={"trust_env": True})
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(args.tohum)
    terimler = terimleri_yukle()
    desen = terim_deseni(terimler)
    spam_guclu, spam_zayif = spam_yukle()
    spam_desen = terim_deseni(spam_guclu | spam_zayif) if (spam_guclu or spam_zayif) else None
    spam_neden = Counter()

    rg_sayilari = {}
    for name in TRAIN_FILES:
        rg_sayilari[name] = satir_grubu_sayisi(fs, f"{BASE}/{name}")
    secim = []
    for _ in range(args.satir_grubu):
        name = rnd.choice(TRAIN_FILES)
        secim.append((name, rnd.randrange(rg_sayilari[name])))
    secim = sorted(set(secim))

    goruldu = set()
    sayim = {"okunan": 0, "kisa": 0, "bozuk_kodlama": 0, "spam": 0, "tekrar": 0, "genel": 0, "tarim": 0}
    t0 = time.time()
    with open(out / "genel.txt", "w", encoding="utf-8") as fg, \
         open(out / "tarim.txt", "w", encoding="utf-8") as ft:
        for i, (name, rg) in enumerate(secim, 1):
            metinler, _ = satir_grubu_oku(fs, f"{BASE}/{name}", rg)
            sira = list(range(len(metinler)))
            rnd.shuffle(sira)
            genel_kota = args.genel_rg_basina
            for j in sira:
                sayim["okunan"] += 1
                text = temizle(metinler[j])
                if text is None:
                    sayim["bozuk_kodlama"] += 1
                    continue
                if len(text) < args.min_chars:
                    sayim["kisa"] += 1
                    continue
                spam = spam_mi(text, spam_desen, spam_guclu, spam_zayif)
                if spam:
                    sayim["spam"] += 1
                    spam_neden.update(spam)
                    continue
                h = hashlib.sha256(text.encode("utf-8")).digest()
                if h in goruldu:
                    sayim["tekrar"] += 1
                    continue
                goruldu.add(h)
                if tarim_mi(text[:args.max_chars], desen, terimler, args.tarim_esik, args.guclu_esik):
                    yaz(ft, text, args.max_chars)
                    sayim["tarim"] += 1
                elif genel_kota > 0:
                    yaz(fg, text, args.max_chars)
                    sayim["genel"] += 1
                    genel_kota -= 1
            if i % 25 == 0 or i == len(secim):
                print(f"  {i}/{len(secim)} satır grubu · genel {sayim['genel']} · tarım {sayim['tarim']}"
                      f" · {time.time() - t0:.0f} sn")

    # Değerlendirme: ayrı test dosyası; eğitimde görülen özetler dışarıda.
    test = {"genel": 0, "tarim": 0, "egitimle_ortak": 0}
    test_rg = satir_grubu_sayisi(fs, f"{BASE}/{TEST_FILE}")
    sira = list(range(test_rg))
    rnd.shuffle(sira)
    with open(out / "test_genel.txt", "w", encoding="utf-8") as fg, \
         open(out / "test_tarim.txt", "w", encoding="utf-8") as ft:
        for rg in sira:
            if test["genel"] >= args.test_genel and test["tarim"] >= args.test_tarim:
                break
            metinler, _ = satir_grubu_oku(fs, f"{BASE}/{TEST_FILE}", rg)
            for text in metinler:
                text = temizle(text)
                if not text or len(text) < args.min_chars or spam_mi(text, spam_desen, spam_guclu, spam_zayif):
                    continue
                if hashlib.sha256(text.encode("utf-8")).digest() in goruldu:
                    test["egitimle_ortak"] += 1
                    continue
                if tarim_mi(text[:args.max_chars], desen, terimler, args.tarim_esik, args.guclu_esik):
                    if test["tarim"] < args.test_tarim:
                        yaz(ft, text, args.max_chars)
                        test["tarim"] += 1
                elif test["genel"] < args.test_genel:
                    yaz(fg, text, args.max_chars)
                    test["genel"] += 1

    manifest = {
        "kaynak": "HuggingFaceFW/fineweb-2 tur_Latn",
        "lisans": "ODC-By 1.0 (veri kümesi); içerik web kaynaklı, FineWeb-2 koşulları",
        "tohum": args.tohum,
        "ayarlar": {k: v for k, v in vars(args).items() if k != "out"},
        "satir_gruplari": [{"dosya": n, "rg": r} for n, r in secim],
        "sayim": sayim,
        "test": test,
        "terim_sayisi": len(terimler),
        "spam_terim": {"guclu": len(spam_guclu), "zayif": len(spam_zayif)},
        "spam_nedenleri": dict(spam_neden.most_common(40)),
        "guclu_terim_sayisi": sum(terimler.values()),
        "sure_sn": round(time.time() - t0, 1),
        "boyut_bayt": {p.name: p.stat().st_size for p in sorted(out.glob("*.txt"))},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"sayim": sayim, "test": test, "boyut_bayt": manifest["boyut_bayt"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
