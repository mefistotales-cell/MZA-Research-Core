"""Motor kaydı, motor başına hazine katkısı ve ortak kanıt sözleşmesi uyumu (run_ledger bunu çağırır).

- Kayıt: config/engines.json (görev, girdi, kalıcı çıktı, bağımlılık, yedek yol, çalıştığı yer, durum).
- Katkı: her çalışmada kalıcı tabloların sayımı (`store_counts`) alınır; önceki çalışmanın sayımıyla farkı, motorun
  `outputs` listesine göre o motorun bu çalışmadaki katkısıdır. Hazine yalnızca büyür; azalma "kayıp" olarak raporlanır.
- Kanıt sözleşmesi (docs/EVIDENCE_CONTRACT.md): kalıcı kayıtlarda kaynak izlenebilirliği ve doğrulama durumu ölçülür;
  uymayan kayıtların sayısı ve örnekleri raporlanır. Ölçüm salt okunurdur; kayıt değiştirilmez.
"""
import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "config/engines.json"
TABLES = ("intake_versions", "intake_sightings", "knowledge_entries", "indicator_observations", "indicator_verifications",
          "analysis_queue", "model_usage", "review_queue_listings", "run_ledger", "server_runs", "turkey_candidates", "cost_observations")
SOURCE_OPTIONAL = {"source_reliability", "editor_correction", "recommendation_outcome"}


def registry(path=REGISTRY):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    names = {e["name"] for e in data["engines"]}
    for e in data["engines"]:
        missing = [d for d in e["depends_on"] if d not in names]
        if missing:
            raise ValueError(f"{e['name']}: kayıtta olmayan bağımlılık {missing}")
    return data


def store_counts(db):
    """Kalıcı tabloların sayımı; filtreli anahtarlar: knowledge_entries:origin=X, analysis_queue:<tür>:<durum>."""
    names = {r[0] for r in db.execute("SHOW TABLES").fetchall()}
    out = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES if t in names}
    if "knowledge_entries" in names:
        for origin, n in db.execute("SELECT origin, count(*) FROM knowledge_entries GROUP BY origin").fetchall():
            out[f"knowledge_entries:origin={origin}"] = n
    if "analysis_queue" in names:
        for kind, status, n in db.execute("SELECT kind, status, count(*) FROM analysis_queue GROUP BY kind, status").fetchall():
            out[f"analysis_queue:{kind}:{status}"] = n
    return out


def contributions(current, previous, reg=None):
    """Motor başına bu çalışmadaki yeni kalıcı kayıt (önceki sayım yoksa 'ilk ölçüm')."""
    reg = reg or registry()
    out = {}
    for e in reg["engines"]:
        if e["status"] != "aktif" or not e["outputs"]:
            continue
        if previous is None:
            out[e["name"]] = {"new_records": None, "note": "ilk ölçüm"}
            continue
        delta = {k: current.get(k, 0) - previous.get(k, 0) for k in e["outputs"]}
        out[e["name"]] = {"new_records": sum(v for v in delta.values() if v > 0), "by_output": delta,
                          **({"loss": {k: v for k, v in delta.items() if v < 0}} if any(v < 0 for v in delta.values()) else {})}
    return out


def _https(url):
    return isinstance(url, str) and url.startswith("https://")


def contract(db, sample=3):
    """Ortak kanıt sözleşmesi uyumu: tablo başına toplam, uyan, yüzde ve uymayan örnekler."""
    names = {r[0] for r in db.execute("SHOW TABLES").fetchall()}
    checks = {}

    def run(table, rows, ok, label):
        bad = [label(r) for r in rows if not ok(r)]
        total = len(rows)
        checks[table] = {"total": total, "compliant": total - len(bad),
                         "percent": round(100 * (total - len(bad)) / total, 1) if total else 100.0, "violations": bad[:sample]}

    if "knowledge_entries" in names:
        rows = [(k, key, json.loads(s or "[]"), o, json.loads(p or "{}")) for k, key, s, o, p in
                db.execute("SELECT kind, key, sources, origin, payload FROM knowledge_entries").fetchall()]

        def ok(r):
            kind, _, sources, origin, payload = r
            if kind not in SOURCE_OPTIONAL and not sources:
                return False
            if any(not _https(s) for s in sources):
                return False
            # Bilimsel motorun kaydı yalnızca künyedir; kesin bulgu sayılmaz.
            return not (origin == "science" and payload.get("verification") != "künye")
        run("knowledge_entries", rows, ok, lambda r: f"{r[0]}:{r[1]}")
    if "intake_versions" in names:
        rows = db.execute("SELECT identity, json_extract_string(payload, '$.url') FROM intake_versions").fetchall()
        run("intake_versions", rows, lambda r: isinstance(r[1], str) and r[1].startswith(("https://", "http://")), lambda r: r[0])
    if "indicator_observations" in names:
        rows = [(i, json.loads(p)) for i, p in db.execute("SELECT identity, payload FROM indicator_observations").fetchall()]
        run("indicator_observations", rows,
            lambda r: _https(r[1].get("source")) and bool(str(r[1].get("source_record") or "").strip()) and bool(r[1].get("unit")),
            lambda r: r[0][:16])
    if "indicator_verifications" in names:
        rows = db.execute("SELECT source, period, source_record FROM indicator_verifications").fetchall()
        run("indicator_verifications", rows, lambda r: _https(r[0]) and bool(r[2]), lambda r: f"{r[0][-40:]}|{r[1]}")
    if "turkey_candidates" in names:
        rows = db.execute("SELECT gap_id, url FROM turkey_candidates").fetchall()
        run("turkey_candidates", rows, lambda r: str(r[1]).startswith(("https://", "http://")), lambda r: f"{r[0]}|{r[1][:60]}")
    if "cost_observations" in names:
        rows = db.execute("SELECT source, product, label, unit, status FROM cost_observations").fetchall()
        run("cost_observations", rows, lambda r: _https(r[0]) and bool(r[3]) and r[4] == "aday", lambda r: f"{r[1]}|{r[2][:40]}")
    if "analysis_queue" in names:
        rows = db.execute("SELECT task_id, status, result FROM analysis_queue WHERE status='done'").fetchall()
        run("analysis_queue", rows, lambda r: r[2] is not None, lambda r: r[0])
    total = sum(c["total"] for c in checks.values())
    compliant = sum(c["compliant"] for c in checks.values())
    return {"percent": round(100 * compliant / total, 1) if total else 100.0, "records": total, "tables": checks}
