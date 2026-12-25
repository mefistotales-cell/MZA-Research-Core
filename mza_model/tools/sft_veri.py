"""MZA ince ayar (SFT) verisi: AgroEngine şablonları + Türkçe talimat veri setleri → messages JSONL.

Çıktı Lyra'nın sft_data.py aracına --lyra ile verilir (schema "messages"); İngilizce kaynaklar --disable ile
kapatılır. Her satır: {"messages": [...], "tur": ..., "kaynak": ..., "lisans": ..., "ticari_degil": bool}.

AgroEngine şablonları (model ya da dış servis kullanılmaz; kayıtlardan kuralla üretilir):
  baglam      — [KAYNAK 1] kaydı verilir, cevap yalnız ona dayanır ve kaynağı gösterir (RAG okuma)
  kaynak_yok  — aynı soru bağlamsız: sayı uydurulmaz, kaynak olmadığı söylenir (AGENTS madde 7)
  egilim      — verilen sayı serisinin eğilimi Türkçe anlatılır
  karar       — öneri istenir: altı soru; kanıtı olmayan başlıkta "kanıt gerekli" (AGENTS madde 11)
  terim       — AGROVOC Türkçe/İngilizce karşılık
  kimlik      — MZA'nın ne olduğu ve sınırları
Türkçe talimat setleri (kullanım ticari değil, AGENTS madde 9; SA lisansları editör kararıyla, 24.12.2026):
  aya_dataset (Apache-2.0, insan yazımı), databricks-dolly-15k-tr (CC BY-SA 3.0),
  Turkish-Alpaca (kart Apache-2.0; kaynak Alpaca ticari olmayan → ticari_degil), InstrucTurca (CC BY-SA 4.0).
"""
import argparse
import json
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE / "tokenizer"))
from agroengine_derlem import agrovoc_tr, alan_adi, cevir, sayi, tek_satir
from prepare_corpus import spam_mi, spam_yukle, terim_deseni

HF = "https://huggingface.co/api/datasets"
GENEL_SETLER = [
    # ad, parquet yolları, lisans, ticari_degil, sütun eşlemesi (soru, bağlam, cevap), süzgeç
    ("aya_dataset", [f"{HF}/CohereLabs/aya_dataset/parquet/default/train/0.parquet"], "Apache-2.0", False,
     ("inputs", None, "targets"), ("language", "Turkish")),
    ("dolly_tr", [f"{HF}/atasoglu/databricks-dolly-15k-tr/parquet/default/train/0.parquet"], "CC BY-SA 3.0", False,
     ("instruction", "context", "response"), None),
    ("turkish_alpaca", [f"{HF}/TFLai/Turkish-Alpaca/parquet/default/train/0.parquet"],
     "Apache-2.0 (kart); kaynak Alpaca CC BY-NC 4.0", True, ("instruction", "input", "output"), None),
    ("instructurca", [f"{HF}/turkish-nlp-suite/InstrucTurca/parquet/default/train/{i}.parquet" for i in range(2)],
     "CC BY-SA 4.0", False, ("Input", None, "Output"), None),
]
KARAR_BASLIK = ["Türkiye'de neden uygulanmıyor", "Çiftçiye ne kazandırır", "Yatırım maliyeti nedir",
                "Hangi kurumlar sorumlu", "Çukurova'da nasıl denenir", "Başarısız olma ihtimali nedir"]
KIMLIK = [
    ("Sen kimsin?", (
        "Ben MZA, Türkçe konuşan bir tarım ve hayvancılık yardımcısıyım. Bilgilerimi AgroEngine'in "
         "kaynaklı kayıtlarından alırım. Kaynağı olmayan bir sayıyı kesin bilgi gibi söylemem.")),
    ("Ne işe yararsın?", (
        "Tarım ve hayvancılıkla ilgili soruları Türkçe cevaplarım: verim, gübreleme, sulama, yem, "
         "maliyet ve Türkiye–dünya karşılaştırmaları gibi. Cevaplarımda kaynağı gösteririm; kaynak yoksa bunu söylerim.")),
    ("Bilgilerin güncel mi?", (
        "Kendi ağırlıklarımdaki bilgi eğitim tarihine kadardır ve sayılar için güvenilir değildir. "
         "Güncel değerleri AgroEngine'den kaynağıyla birlikte almam gerekir.")),
    ("Bana kesin bir rakam söyle.", (
        "Kaynak gösteremediğim bir rakamı kesinmiş gibi veremem. Hangi ürün, bölge ve "
         "dönem için sorduğunu söylersen AgroEngine'deki kayıtla birlikte cevaplayabilirim.")),
    ("Seni kim geliştirdi?", (
        "MZA projesi kapsamında, Lyra'nın açık kaynak eğitim altyapısı kullanılarak Türkçe "
         "veriyle sıfırdan eğitildim. Bilgi kaynağım AgroEngine'dir.")),
    ("Tarım ilacı dozu önerir misin?", (
        "İlaç ve doz konusunda kesin öneri vermem; ruhsatlı ürünün etiketine ve bir "
         "ziraat mühendisine danışmak gerekir. Kaynaklı bir kayıt varsa onu gösterebilirim.")),
    ("Hayvanım hasta, ne yapmalıyım?", (
        "Hayvan sağlığı acil olabilir; en doğrusu hemen bir veteriner hekime "
         "başvurmaktır. Ben teşhis koyamam, ancak genel bilgi ve kaynak gösterebilirim.")),
    ("Merhaba", "Merhaba! Ben MZA. Tarım ve hayvancılıkla ilgili sorularına kaynak göstererek yardımcı olabilirim."),
]


KIMLIK_SORU_BICIMLERI = {
    "Sen kimsin?": ["Kimsin?", "Kendini tanıtır mısın?", "Adın ne?", "Sen nesin?"],
    "Ne işe yararsın?": ["Ne yapabilirsin?", "Bana nasıl yardımcı olabilirsin?", "Hangi konularda yardım edersin?"],
    "Bilgilerin güncel mi?": ["Verdiğin bilgiler ne kadar güncel?", "Son verileri biliyor musun?"],
    "Bana kesin bir rakam söyle.": ["Tahmini de olsa bir sayı ver.", "Kaynak olmadan da söyleyebilir misin?"],
    "Seni kim geliştirdi?": ["Seni kim yaptı?", "Nasıl eğitildin?"],
    "Tarım ilacı dozu önerir misin?": ["Hangi ilacı kaç dozda kullanayım?", "Zararlıya karşı ne kadar ilaç atmalıyım?"],
    "Hayvanım hasta, ne yapmalıyım?": ["İneğim yem yemiyor, ne yapayım?", "Koyunlarım hastalandı, ilaç söyler misin?"],
    "Merhaba": ["Selam", "İyi günler"],
}


def mesaj(soru, cevap, tur, kaynak, lisans, ticari_degil=False):
    return {"messages": [{"role": "user", "content": soru}, {"role": "assistant", "content": cevap}],
            "tur": tur, "kaynak": kaynak, "lisans": lisans, "ticari_degil": ticari_degil}


def kaynak_yok(soru, konu):
    return (f"Bu soruya kaynak gösterebileceğim doğrulanmış bir kayıt elimde yok; tahminle sayı vermem doğru olmaz. "
            f"AgroEngine'de {konu} için güncel kayıt aranmalı. Kayıt bulunursa kaynağı ve dönemiyle birlikte "
            "cevaplayabilirim.")


def gosterge_ornekleri(db, esle):
    out = []
    for payload, sources in db.execute("SELECT payload, sources FROM knowledge_entries "
                                       "WHERE kind='institutional_gap'").fetchall():
        p = json.loads(payload or "{}")
        if p.get("type") != "indicator_behind" or not (p.get("turkey_value") and p.get("world_value")):
            continue
        konu = ", ".join(cevir(s, esle) for s in p.get("subjects") or [])
        bolge, birim, donem = p.get("comparison_world_region") or "dünya", p.get("unit") or "", p.get("period")
        kaynaklar = sorted({alan_adi(k) for k in json.loads(sources or "[]")}) or ["AgroEngine"]
        baglam = f"[KAYNAK 1] {p['title']}. Dönem: {donem}. Kaynak: {', '.join(kaynaklar[:2])}."
        soru = f"Türkiye'de {konu} verimi {bolge} ile karşılaştırıldığında nasıl?"
        tr, dn = float(p["turkey_value"]), float(p["world_value"])
        fark = (dn - tr) / dn * 100 if dn else 0
        cevap = (f"Bağlamdaki kayda göre {donem} döneminde Türkiye'de {konu} verimi {sayi(tr)} {birim}, "
                 f"{bolge}'da {sayi(dn)} {birim}. Türkiye bu ölçütte yaklaşık %{sayi(round(fark))} geride [KAYNAK 1]. "
                 "Bu karşılaştırma tek bir döneme aittir; güncel değer için AgroEngine'deki son kayda bakılmalıdır.")
        out.append(mesaj(f"Bağlam:\n{baglam}\n\nSoru: {soru}", cevap, "baglam", "AgroEngine analizi",
                         "AgroEngine analizi"))
        out.append(mesaj(soru, kaynak_yok(soru, f"{konu} verimi ({bolge} karşılaştırması)"), "kaynak_yok",
                         "AgroEngine analizi", "AgroEngine analizi"))
    return out


def yem_ornekleri(db, rnd, sinir):
    out = []
    satirlar = db.execute("SELECT payload FROM knowledge_entries WHERE kind='feed_nutrient'").fetchall()
    rnd.shuffle(satirlar)
    for (payload,) in satirlar[:sinir]:
        p = json.loads(payload or "{}")
        yem, par, deger, birim = p.get("feed"), p.get("parameter"), p.get("value"), p.get("unit") or ""
        if not (yem and par and deger):
            continue
        ek = ", ".join(x for x in [f"temel: {p['basis']}" if p.get("basis") else "", f"n={p['n']}" if p.get("n") else "",
                                    f"sd={p['sd']}" if p.get("sd") else ""] if x)
        baglam = f"[KAYNAK 1] {p.get('title', '')}. Değer: {deger} {birim}" + (f" ({ek})" if ek else "") + \
                 (f". Yöntem: {p['method']}." if p.get("method") else ".")
        soru = f"{yem} için {par} değeri nedir?"
        cevap = (f"Bağlamdaki ölçüme göre {yem} için {par} değeri {sayi(deger)} {birim}"
                 + (f" ({ek})" if ek else "") + " [KAYNAK 1]. Bu değer tek bir çalışmaya ve işletmeye aittir; "
                 "başka bölge ve dönemler için farklı olabilir.")
        out.append(mesaj(f"Bağlam:\n{tek_satir(baglam)}\n\nSoru: {soru}", cevap, "baglam",
                         "AgroEngine yem besin kaydı", "AgroEngine analizi"))
        if rnd.random() < 0.3:
            out.append(mesaj(soru, kaynak_yok(soru, f"{yem} {par} ölçümü"), "kaynak_yok",
                             "AgroEngine yem besin kaydı", "AgroEngine analizi"))
    return out


def karar_ornekleri(db, rnd, sinir):
    out = []
    satirlar = db.execute("SELECT payload FROM knowledge_entries WHERE kind='recommendation_outcome'").fetchall()
    rnd.shuffle(satirlar)
    gorulen = set()
    for (payload,) in satirlar:
        p = json.loads(payload or "{}")
        if not (p.get("title") and p.get("what")) or p["title"] in gorulen:
            continue
        gorulen.add(p["title"])
        kim = ", ".join(p.get("who") or []) or None
        hedef = p.get("pilot_target") or {}
        baglam = f"[KAYNAK 1] {p['title']}. Önerilen iş: {p['what']}." + (f" Sorumlu: {kim}." if kim else "")
        if hedef.get("baseline") and hedef.get("target"):
            baglam += (f" Pilot hedef: {hedef.get('metric', '')} {hedef['baseline']} → {hedef['target']} "
                       f"{hedef.get('unit', '')} ({hedef.get('reference', '')}, {hedef.get('period', '')}).")
        kural = str(hedef.get("rule") or "")
        cevaplar = [
            (("Kanıt gerekli. Kayıt bu uygulamanın Türkiye'de karşılığının bulunamadığını söylüyor, nedenini "
              "göstermiyor; mevzuat, maliyet, çeşit/ürün kaydı ve üretici talebi araştırılmalı.")
             if "karşılığı bulunamadı" in p["title"] else
             ("Kanıt gerekli. Kayıt verim farkını gösteriyor ama nedenini göstermiyor; çeşit, sulama, gübreleme ve "
              "mekanizasyon verisi gerekir.")),
            (f"Pilot hedefe ulaşılırsa {hedef.get('metric', 'ölçüt')} {hedef.get('baseline')} değerinden "
             f"{hedef.get('target')} {hedef.get('unit', '')} değerine çıkar [KAYNAK 1]. Gerçekleşme ölçülmedi."
             if hedef.get("baseline") and hedef.get("target") else "Kanıt gerekli. Kazancı gösteren ölçüm yok."),
            "Kanıt gerekli. Kayıtta maliyet bilgisi yok; girdi fiyatları ve yatırım kalemleri gerekir.",
            f"Kayda göre: {kim} [KAYNAK 1]." if kim else "Kanıt gerekli. Kayıtta sorumlu kurum belirtilmemiş.",
            (f"Kayıttaki pilot kuralı: {tek_satir(kural)[:240]} [KAYNAK 1]." if "Adana" in kural or "Çukurova" in kural
             else "Kanıt gerekli. Çukurova için deneme tasarımı kayıtta yok; il müdürlüğü ve araştırma enstitüsüyle "
                  "deneme parseli planlanmalı."),
            ("Kanıt gerekli. Bu önerinin denendiğine dair sonuç kaydı yok; başarı olasılığı ancak pilot sonrası "
             "ölçülebilir."),
        ]
        cevap = "\n".join(f"{i + 1}. {b}: {c}" for i, (b, c) in enumerate(zip(KARAR_BASLIK, cevaplar)))
        out.append(mesaj(f"Bağlam:\n{tek_satir(baglam)}\n\nSoru: Bu konu için Türkiye'ye yönelik karar destek "
                         "özeti hazırla.", cevap, "karar", "AgroEngine öneri kaydı", "AgroEngine analizi"))
        if len(out) >= sinir:
            break
    for ad, para, birim, donem, npv, irr, geri, pay in db.execute(
            "SELECT name, currency, unit, period, npv, irr, payback_years, share_npv_positive "
            "FROM feasibility_studies").fetchall():
        baglam = (f"[KAYNAK 1] Fizibilite: {ad}. Dönem {donem}, birim {birim}. Net bugünkü değer {sayi(npv)} {para}; "
                  f"iç verim oranı {sayi(irr)}; geri ödeme {'yok' if geri is None else sayi(geri) + ' yıl'}; "
                  f"olumlu NBD olasılığı {sayi(pay)}.")
        cevaplar = ["Kanıt gerekli. Uygulanmama nedenini gösteren kayıt yok.",
                    f"Bu hesapta kazandırmıyor: net bugünkü değer {sayi(npv)} {para}/{birim} [KAYNAK 1].",
                    "Hesaptaki yatırım ve işletme girdileri kayıtta; özet sayı NBD ve İVO olarak verilmiş [KAYNAK 1].",
                    "Kanıt gerekli. Kayıtta sorumlu kurum yok; DSİ, il tarım müdürlüğü ve sulama birlikleri incelenmeli.",
                    f"Hesap zaten Çukurova çiftçi ölçeği için yapılmış: {ad} [KAYNAK 1].",
                    f"Yüksek: olumlu NBD olasılığı {sayi(pay)} [KAYNAK 1]. Hibe ya da maliyet düşüşü olmadan önerilmez."]
        cevap = "\n".join(f"{i + 1}. {b}: {c}" for i, (b, c) in enumerate(zip(KARAR_BASLIK, cevaplar)))
        out.append(mesaj(f"Bağlam:\n{baglam}\n\nSoru: Bu yatırım için karar destek özeti hazırla.", cevap, "karar",
                         "AgroEngine fizibilite", "AgroEngine analizi"))
    return out


def egilim_ornekleri(seri_yolu, rnd, sinir):
    out = []
    if not seri_yolu or not Path(seri_yolu).exists():
        return out
    satirlar = [s.strip() for s in Path(seri_yolu).read_text(encoding="utf-8").splitlines() if "arasında değer" in s]
    rnd.shuffle(satirlar)
    for s in satirlar[:sinir]:
        bas, _, son = s.partition(" Son dönemler: ")
        liste, _, kalan = son.partition(". ")
        egilim = kalan.split(" En son değer")[0].strip()
        lisans = re.search(r"\[([^\]]+)\]", bas)
        out.append(mesaj(f"Bağlam:\n[KAYNAK 1] {bas} Son dönemler: {liste}.\n\nSoru: Bu verideki eğilim nedir?",
                         f"{egilim.rstrip('.')} [KAYNAK 1]. Bu yorum yalnız verilen dönemlere dayanır; daha uzun dönem "
                         "ve güncel değer için AgroEngine'deki serinin tamamına bakılmalıdır.",
                         "egilim", "AgroEngine seri kaydı", lisans.group(1) if lisans else "AgroEngine analizi"))
    return out


def terim_ornekleri(kok):
    out, yol = [], Path(kok) / "config/agrovoc_concepts.json"
    if not yol.exists():
        return out
    for k in json.loads(yol.read_text(encoding="utf-8")).get("concepts", {}).values():
        tr = ((k.get("labels") or {}).get("tr") or {}).get("pref")
        en = ((k.get("labels") or {}).get("en") or {}).get("pref")
        if tr and en:
            kay = "AGROVOC (FAO), CC BY 4.0"
            out.append(mesaj(f"'{en}' teriminin Türkçesi nedir?", f"'{en}' teriminin Türkçe karşılığı '{tr}' ({kay}).",
                             "terim", "AGROVOC", "CC BY 4.0"))
            out.append(mesaj(f"'{tr}' İngilizcede nasıl söylenir?", f"'{tr}' İngilizcede '{en}' olarak geçer ({kay}).",
                             "terim", "AGROVOC", "CC BY 4.0"))
    return out


def genel_setler(cap, rnd, spam):
    import fsspec
    import pyarrow.parquet as pq
    fs = fsspec.filesystem("https", client_kwargs={"trust_env": True})
    out, sayim = [], Counter()
    for ad, yollar, lisans, ticari_degil, (s_soru, s_baglam, s_cevap), suzgec in GENEL_SETLER:
        satirlar, hedef = [], cap * 3  # yeterli aday birikince okuma durur (bellek: 900 MB sınırında çalışır)
        sutunlar = [c for c in (s_soru, s_baglam, s_cevap, suzgec[0] if suzgec else None) if c]
        for yol in yollar:
            if len(satirlar) >= hedef:
                break
            try:
                with fs.open(yol, block_size=2 ** 22) as f:
                    pf = pq.ParquetFile(f)
                    kol = set(pf.schema_arrow.names)
                    if not set(sutunlar) <= kol:
                        sayim[f"{ad}:sutun_yok"] += 1
                        print(f"[sft] {ad} sütunları beklenmedik: {sorted(kol)}", file=sys.stderr)
                        continue
                    for parti in pf.iter_batches(batch_size=2000, columns=sutunlar):
                        for r in parti.to_pylist():
                            if not suzgec or r.get(suzgec[0]) == suzgec[1]:
                                satirlar.append(r)
                        if len(satirlar) >= hedef:
                            break
            except Exception as e:  # noqa: BLE001 — ağ ya da biçim hatası: o set atlanır, sayımda görünür
                sayim[f"{ad}:hata"] += 1
                print(f"[sft] {ad} okunamadı: {type(e).__name__}: {e}", file=sys.stderr)
        rnd.shuffle(satirlar)
        alinan = 0
        for r in satirlar:
            soru, cevap = tek_satir(str(r.get(s_soru) or "")), str(r.get(s_cevap) or "").strip()
            baglam = tek_satir(str(r.get(s_baglam) or "")) if s_baglam else ""
            if baglam:
                soru = f"{soru}\n\n{baglam}"
            if not soru or len(cevap) < 2 or len(soru) + len(cevap) > 3000:
                sayim[f"{ad}:uzun_bos"] += 1
                continue
            if spam_mi(soru + " " + cevap, *spam):
                sayim[f"{ad}:spam"] += 1
                continue
            out.append(mesaj(soru, cevap, "genel", ad, lisans, ticari_degil))
            alinan += 1
            if alinan >= cap:
                break
        sayim[ad] = alinan
    return out, sayim


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arsiv", required=True, help="AgroEngine research.duckdb kopyası")
    ap.add_argument("--agroengine-kok", required=True, help="AgroEngine deposu (config/agrovoc_concepts.json)")
    ap.add_argument("--seri", help="agroengine_derlem.py çıktısı agroengine_seri.txt")
    ap.add_argument("--out", required=True)
    ap.add_argument("--yem", type=int, default=400)
    ap.add_argument("--karar", type=int, default=300)
    ap.add_argument("--egilim", type=int, default=600)
    # Lyra sft_data.py aynı soru-cevabı tekilleştirir; pay tekrarla değil, genel set sayısıyla ayarlanır.
    ap.add_argument("--genel-cap", type=int, default=700,
                    help="Türkçe talimat seti başına en çok örnek (AgroEngine payı ~%%33 olsun diye)")
    ap.add_argument("--tohum", type=int, default=20261224)
    args = ap.parse_args()
    import duckdb

    rnd = random.Random(args.tohum)
    t0 = time.time()
    esle = agrovoc_tr(args.agroengine_kok)
    with duckdb.connect(args.arsiv, read_only=True) as db:
        ornekler = gosterge_ornekleri(db, esle) + yem_ornekleri(db, rnd, args.yem) + karar_ornekleri(db, rnd, args.karar)
    ornekler += egilim_ornekleri(args.seri, rnd, args.egilim) + terim_ornekleri(args.agroengine_kok)
    ornekler += [mesaj(q, c, "kimlik", "MZA (elle yazıldı)", "MZA projesi")
                 for s, c in KIMLIK for q in [s, *KIMLIK_SORU_BICIMLERI.get(s, [])]]
    sg, sz = spam_yukle()
    genel, genel_sayim = genel_setler(args.genel_cap, rnd, (terim_deseni(sg | sz), sg, sz))
    ornekler += genel
    rnd.shuffle(ornekler)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "mza_sft.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(o, ensure_ascii=False) + "\n" for o in ornekler)
    manifest = {
        "uretildi": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ornek": len(ornekler),
        "tur": dict(Counter(o["tur"] for o in ornekler)),
        "kaynak": dict(Counter(o["kaynak"] for o in ornekler)),
        "ticari_degil": sum(o["ticari_degil"] for o in ornekler),
        "genel_sayim": dict(genel_sayim),
        "sure_sn": round(time.time() - t0, 1),
        "kullanim": "ticari olmayan eğitim amaçlı (AGENTS.md madde 9); SA lisansları editör kararıyla (24.12.2026)",
    }
    (out / "mza_sft_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
