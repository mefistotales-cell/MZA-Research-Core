"""MZA ön eğitim derlemi: AgroEngine hazinesinden ve belgelerinden Türkçe alan metni.

Girdi:
  --arsiv           AgroEngine `data` dalındaki archive/research.duckdb kopyası (salt okunur açılır)
  --agroengine-kok  AgroEngine deposunun kopyası (docs/, MODULES.md, config/agrovoc_concepts.json)
Çıktı: <out>/agroengine.txt (Türkçe analiz, karşılaştırma, fizibilite, belge), <out>/agroengine_seri.txt
(sayı serileri: son SERI_DONEM dönem + Türkçe eğilim cümlesi), satır başına bir belge; ve
<out>/agroengine_manifest.json.

Lisans kapısı (AGENTS.md madde 11; ticari olmayan eğitim amaçlı kullanım, madde 9):
  - AgroEngine'in kendi analiz kayıtları (eksik, karşılaştırma, öneri sonucu, fizibilite, editör düzeltmesi)
    ve belgeleri: kullanıcının kendi içeriği.
  - Kaynak verisi yalnız lisansı doğrulanmış kaynaklardan: FAOSTAT (CC BY 4.0), Eurostat ve AB Tarım-Gıda
    portalı (CC BY 4.0), USDA PSD / ERS (ABD kamu malı), hayvancılıkta kayıt düzeyinde 'CC BY 4.0'.
  - Haber kaynaklı kayıtlar, makale özetleri, ticaret borsası ve lisansı doğrulanmamış kaynaklar ALINMAZ.
Her belge kaynağını ve dönemini taşır. Sayılar model ağırlığında "bilgi" sayılmaz; MZA cevaplarındaki
sayılar RAG ile AgroEngine'den gelir. Bu derlemin amacı terminoloji, Türkçe tarım dili ve kaynak gösterme
alışkanlığıdır.
"""
import argparse
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

KENDI_ANALIZ = {"institutional_gap", "recommendation_outcome", "technology", "gap_closure",
                "editor_correction", "market_price", "feed_nutrient"}
ACIK_VERI_KAYNAK = {"Eurostat": "CC BY 4.0", "USDA PSD": "ABD kamu malı",
                    "Avrupa Komisyonu Tarım-Gıda Veri Portalı": "CC BY 4.0"}
MALIYET_KURUM = {"USDA ERS": "ABD kamu malı"}
HAYVANCILIK_LISANS = {"CC BY 4.0"}
BELGE_SINIRI = 4000  # karakter; Lyra ve tokenizer derlemiyle aynı
SERI_DONEM = 5       # seri başına yalnız son N dönem (21.12.2026: uzun seriler rakam tokenlerine boğuyordu)


def agrovoc_tr(kok):
    """İngilizce ürün anahtarı / adı → Türkçe tercih edilen ad (AGROVOC, CC BY 4.0)."""
    yol = Path(kok) / "config/agrovoc_concepts.json"
    esle = {}
    if yol.exists():
        for anahtar, k in json.loads(yol.read_text(encoding="utf-8")).get("concepts", {}).items():
            tr = ((k.get("labels") or {}).get("tr") or {}).get("pref")
            en = ((k.get("labels") or {}).get("en") or {})
            if tr:
                for ad in [anahtar, en.get("pref"), *(en.get("alt") or [])]:
                    if ad:
                        esle[str(ad).lower().replace("_", " ")] = tr
    return esle


def cevir(ad, esle):
    if ad is None:
        return ""
    return esle.get(str(ad).lower().replace("_", " "), str(ad))


def alan_adi(url):
    try:
        return urlparse(url).netloc.removeprefix("www.") or url
    except (TypeError, ValueError):
        return str(url)


def sayi(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{v:,.0f}".replace(",", ".") if abs(v) >= 100 else f"{v:g}".replace(".", ",")


def tek_satir(metin):
    return re.sub(r"\s+", " ", metin).strip()


def parcala(metin, sinir=BELGE_SINIRI):
    """Uzun metni cümle sınırlarına yakın parçalara böler."""
    metin = tek_satir(metin)
    while len(metin) > sinir:
        kes = metin.rfind(". ", 0, sinir)
        kes = kes + 1 if kes > sinir // 2 else sinir
        yield metin[:kes].strip()
        metin = metin[kes:].strip()
    if metin:
        yield metin


SERI_GRUPLARI = ("acik_veri", "hayvancilik", "gosterge", "maliyet")


class Derlem:
    """İki dosya: agroengine.txt (Türkçe analiz, karşılaştırma, fizibilite, belge) ve agroengine_seri.txt
    (sayı serileri). veri_hazirla.py anlatımı daha çok, seriyi daha az tekrarlar."""

    def __init__(self, path):
        self.f = path.open("w", encoding="utf-8")
        self.f_seri = path.with_name(path.stem + "_seri.txt").open("w", encoding="utf-8")
        self.sayim = Counter()
        self.lisans = defaultdict(Counter)

    def yaz(self, grup, lisans, metin):
        hedef = self.f_seri if grup.startswith(SERI_GRUPLARI) else self.f
        for parca in parcala(metin):
            if len(parca) >= 80:
                hedef.write(parca + "\n")
                self.sayim[grup] += 1
                self.lisans[grup][lisans] += 1

    def kapat(self):
        self.f.close()
        self.f_seri.close()


def bilgi_kayitlari(db, d, esle):
    for kind, payload, sources in db.execute(
            "SELECT kind, payload, sources FROM knowledge_entries WHERE kind IN ({})".format(
                ",".join("?" * len(KENDI_ANALIZ))), sorted(KENDI_ANALIZ)).fetchall():
        try:
            p = json.loads(payload) if payload else {}
        except json.JSONDecodeError:
            continue
        baslik = p.get("title") or p.get("baslik") or p.get("name")
        if not baslik:
            continue
        parcalar = [baslik.rstrip(".") + "."]
        konu = ", ".join(cevir(s, esle) for s in (p.get("subjects") or []))
        if konu:
            parcalar.append(f"Konu: {konu}.")
        for alan, etiket in (("period", "Dönem"), ("unit", "Birim"), ("confidence", "Güven"),
                             ("status", "Durum")):
            if p.get(alan):
                parcalar.append(f"{etiket}: {p[alan]}.")
        try:
            kaynaklar = json.loads(sources) if isinstance(sources, str) else (sources or [])
        except json.JSONDecodeError:
            kaynaklar = []
        if kaynaklar:
            parcalar.append("Kaynak: " + ", ".join(sorted({alan_adi(k) for k in kaynaklar})[:4]) + ".")
        d.yaz(f"bilgi:{kind}", "AgroEngine analizi", " ".join(parcalar))


def karsilastirmalar(db, d, esle):
    for (baslik, metrik, konu, donem, tr, dunya, bolge, birim, fark, yon, guven, kanit) in db.execute(
            "SELECT title, metric, subjects, period, turkey_value, world_value, world_region, unit, "
            "percent_difference, direction, confidence, evidence FROM comparisons "
            "WHERE status IS NULL OR status <> 'superseded'").fetchall():
        if not baslik:
            continue
        s = [baslik.rstrip(".") + "."]
        if tr and dunya:
            s.append(f"Türkiye: {sayi(tr)} {birim or ''}; {bolge or 'dünya'}: {sayi(dunya)} {birim or ''}"
                     + (f" ({donem})" if donem else "") + ".")
        if fark not in (None, ""):
            s.append(f"Fark: %{sayi(fark)} ({yon or 'yön belirtilmemiş'}).")
        if guven:
            s.append(f"Güven: {guven}.")
        try:
            k = json.loads(kanit) if isinstance(kanit, str) else (kanit or [])
        except json.JSONDecodeError:
            k = []
        if k:
            s.append("Kaynak: " + ", ".join(sorted({alan_adi(x) for x in k})[:4]) + ".")
        d.yaz("karsilastirma", "AgroEngine analizi", " ".join(s))


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def egilim_cumlesi(noktalar):
    """Pencerenin ilk ve son dönemini Türkçe cümleyle karşılaştırır; sayı olmayan değerde boş döner."""
    (p0, v0), (p1, v1) = noktalar[0], noktalar[-1]
    a, b = _float(v0), _float(v1)
    if a is None or b is None or p0 == p1:
        return ""
    if a == 0:
        yon = "arttı" if b > 0 else ("azaldı" if b < 0 else "değişmedi")
        return f" {p0}–{p1} arasında değer {yon}."
    oran = (b - a) / abs(a) * 100
    if abs(oran) < 1:
        return f" {p0}–{p1} arasında değer yatay seyretti."
    yon = "arttı" if oran > 0 else "azaldı"
    return f" {p0}–{p1} arasında değer yaklaşık %{sayi(round(abs(oran)))} {yon}."


def seri_yaz(d, grup, lisans, baslik, noktalar):
    """Yalnız son SERI_DONEM dönem yazılır, ardından Türkçe eğilim cümlesi gelir. Sayılar ağırlıkta bilgi
    sayılmaz (cevaplardaki sayılar RAG'den gelir); amaç seri anlatımı ve kaynak gösterme alışkanlığıdır."""
    noktalar = sorted(noktalar)[-SERI_DONEM:]
    if not noktalar:
        return
    liste = "; ".join(f"{p}: {sayi(v)}" for p, v in noktalar)
    son_p, son_v = noktalar[-1]
    d.yaz(grup, lisans, f"{baslik} Son dönemler: {liste}.{egilim_cumlesi(noktalar)} "
                        f"En son değer {son_p} dönemine ait: {sayi(son_v)}.")


def acik_veri(db, d, esle):
    seriler = defaultdict(list)
    for kaynak, veri_seti, konu, bolge, olcu, birim, atif, donem, deger in db.execute(
            "SELECT source, dataset, subject, region, measure, unit, citation, period, value "
            "FROM open_data_records WHERE source IN ({})".format(",".join("?" * len(ACIK_VERI_KAYNAK))),
            sorted(ACIK_VERI_KAYNAK)).fetchall():
        seriler[(kaynak, veri_seti, konu, bolge, olcu, birim, atif)].append((donem, deger))
    for (kaynak, veri_seti, konu, bolge, olcu, birim, atif), n in seriler.items():
        baslik = (f"{bolge or ''} {cevir(konu, esle)} — {olcu} ({birim or 'birim yok'}). "
                  f"Kaynak: {atif or kaynak} [{ACIK_VERI_KAYNAK[kaynak]}].")
        seri_yaz(d, f"acik_veri:{kaynak}", ACIK_VERI_KAYNAK[kaynak], tek_satir(baslik), n)


def hayvancilik(db, d, esle):
    seriler = defaultdict(list)
    for ulke, il, tur, kalem, gosterge, birim, lisans, url, donem, deger in db.execute(
            "SELECT ulke, il, tur, kalem, gosterge, birim, lisans, kaynak_url, donem, deger "
            "FROM livestock_records WHERE lisans IN ({})".format(",".join("?" * len(HAYVANCILIK_LISANS))),
            sorted(HAYVANCILIK_LISANS)).fetchall():
        seriler[(ulke, il, tur, kalem, gosterge, birim, lisans, alan_adi(url))].append((donem, deger))
    for (ulke, il, tur, kalem, gosterge, birim, lisans, kaynak), n in seriler.items():
        yer = f"{ulke}{' / ' + il if il else ''}"
        baslik = (f"Hayvancılık ({tur.replace('_', ' ') if tur else 'tür yok'}): {yer}, {cevir(kalem, esle)}, "
                  f"{(gosterge or '').replace('_', ' ')} ({birim or 'birim yok'}). Kaynak: {kaynak} [{lisans}].")
        seri_yaz(d, "hayvancilik", lisans, tek_satir(baslik), n)


def gostergeler(db, d, esle):
    seriler = defaultdict(list)
    for metrik, bolge, donem, payload in db.execute(
            "SELECT metric, region, period, payload FROM indicator_observations").fetchall():
        try:
            p = json.loads(payload) if payload else {}
        except json.JSONDecodeError:
            continue
        kaynak = p.get("source") or ""
        if "fao.org" not in kaynak:  # yalnız FAOSTAT (CC BY 4.0)
            continue
        konu = cevir(p.get("subject") or p.get("item") or "", esle)
        seriler[(metrik, bolge, konu, p.get("unit") or "")].append((donem, p.get("value")))
    for (metrik, bolge, konu, birim), n in seriler.items():
        baslik = (f"Gösterge {(metrik or '').replace('_', ' ')}: {bolge}{', ' + konu if konu else ''}"
                  f"{' (' + birim + ')' if birim else ''}. Kaynak: FAOSTAT [CC BY 4.0].")
        seri_yaz(d, "gosterge:faostat", "CC BY 4.0", tek_satir(baslik), n)


def maliyetler(db, d, esle):
    seriler = defaultdict(list)
    for kurum, bolge, urun, etiket, donem, deger, birim, yontem in db.execute(
            "SELECT institution, region, product, label, period, value, unit, method FROM cost_observations "
            "WHERE institution IN ({})".format(",".join("?" * len(MALIYET_KURUM))),
            sorted(MALIYET_KURUM)).fetchall():
        seriler[(kurum, bolge, cevir(urun, esle), etiket, birim, yontem)].append((donem, deger))
    for (kurum, bolge, urun, etiket, birim, yontem), n in seriler.items():
        baslik = (f"Üretim maliyeti: {bolge}, {urun} — {etiket} ({birim}). Yöntem: {yontem}. "
                  f"Kaynak: {kurum} [{MALIYET_KURUM[kurum]}].")
        seri_yaz(d, "maliyet:usda_ers", MALIYET_KURUM[kurum], tek_satir(baslik), n)


def fizibilite(db, d, esle):
    for ad, para, birim, donem, npv, irr, geri, pay, olculen, varsayim in db.execute(
            "SELECT name, currency, unit, period, npv, irr, payback_years, share_npv_positive, "
            "measured_inputs, assumed_inputs FROM feasibility_studies").fetchall():
        s = (f"Fizibilite: {ad}. Dönem {donem}, birim {birim}, para birimi {para}. "
             f"Net bugünkü değer {sayi(npv)} {para}; iç verim oranı {sayi(irr)}; geri ödeme "
             f"{'yok' if geri is None else sayi(geri) + ' yıl'}; olumlu NBD olasılığı {sayi(pay)}. "
             f"Ölçülen girdiler: {tek_satir(str(olculen))[:600]}. Varsayılan girdiler: {tek_satir(str(varsayim))[:600]}. "
             "Kaynak: AgroEngine ekonomik hesap motoru.")
        d.yaz("fizibilite", "AgroEngine analizi", s)


def belgeler(kok, d):
    """AgroEngine Türkçe belgeleri: markdown işaretleri sadeleştirilir, kod blokları atlanır."""
    yollar = [Path(kok) / "MODULES.md", Path(kok) / "README.md", Path(kok) / "ROADMAP.md",
              *sorted((Path(kok) / "docs").rglob("*.md"))]
    for yol in yollar:
        if not yol.exists():
            continue
        metin = re.sub(r"```.*?```", " ", yol.read_text(encoding="utf-8", errors="replace"), flags=re.DOTALL)
        metin = re.sub(r"`([^`]*)`", r"\1", metin)
        metin = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", metin)
        metin = re.sub(r"^[#>*\-|\s]+", "", metin, flags=re.MULTILINE)
        metin = metin.replace("|", " ").replace("**", "")
        d.yaz("belge", "AgroEngine belgesi (kullanıcının kendi içeriği)",
              f"AgroEngine belgesi {yol.relative_to(kok)}: {metin}")


def main():
    global SERI_DONEM
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arsiv", required=True)
    ap.add_argument("--agroengine-kok", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seri-donem", type=int, default=SERI_DONEM, help="seri başına son kaç dönem yazılır")
    args = ap.parse_args()
    SERI_DONEM = max(1, args.seri_donem)
    import duckdb

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    esle = agrovoc_tr(args.agroengine_kok)
    d = Derlem(out / "agroengine.txt")
    t0 = time.time()
    with duckdb.connect(args.arsiv, read_only=True) as db:
        tablolar = {r[0] for r in db.execute("SHOW TABLES").fetchall()}
        for tablo, is_ in (("knowledge_entries", bilgi_kayitlari), ("comparisons", karsilastirmalar),
                           ("open_data_records", acik_veri), ("livestock_records", hayvancilik),
                           ("indicator_observations", gostergeler), ("cost_observations", maliyetler),
                           ("feasibility_studies", fizibilite)):
            if tablo in tablolar:
                is_(db, d, esle)
    belgeler(args.agroengine_kok, d)
    d.kapat()
    manifest = {
        "uretildi": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "arsiv": str(args.arsiv),
        "belge_sayisi": dict(d.sayim),
        "lisans": {g: dict(c) for g, c in d.lisans.items()},
        "agrovoc_esleme": len(esle),
        "seri_donem": SERI_DONEM,
        "bayt": {ad: (out / ad).stat().st_size for ad in ("agroengine.txt", "agroengine_seri.txt")},
        "sure_sn": round(time.time() - t0, 1),
        "alinmayanlar": "haber kaynaklı gelişmeler, makale özetleri, ticaret borsaları, MGM, TEPGE, DergiPark, "
                        "lisansı 'doğrulanamadı' hayvancılık kayıtları, işletim kayıtları (source_reliability)",
    }
    (out / "agroengine_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
