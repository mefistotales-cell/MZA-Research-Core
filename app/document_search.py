"""Build a read-only search index for MZA from AgroEngine's research outputs."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
INDEX = "document-search.sqlite"


def rows(folder, observations):
    for page in sorted((folder / "document-pages").glob("*.json")):
        r = json.loads(page.read_text(encoding="utf-8"))
        yield ("pdf_page", r["method"], r["source"], "", r["text"], f"sayfa {r['page']}",
               {k: r[k] for k in ("revision", "page", "total_pages", "truncated")})
    for name, field in (("content-report.json", "records"), ("science-report.json", "results"),
                        ("pdf-tables.json", "results"), (observations, "observations")):
        path = folder / name
        if name != observations and not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))[field]
        if field == "records":
            for r in data:
                readable = r.get("status") == "ok"
                yield ("web", "excerpt" if readable else "unread", r["url"], r.get("title", ""),
                       r.get("preview", "") if readable else "", "", {})
        elif name == "science-report.json":
            for papers in data.values():
                for p in papers:
                    yield ("paper", "metadata", p["url"], p["title"], "", p.get("doi", ""), {})
        else:
            for r in data:
                state = r.get("status", "aday") if name == "pdf-tables.json" else "doğrulandı"
                if r.get("consistent_across_tables") is False:
                    state = "uyuşmuyor"
                fields = {k: r[k] for k in ("subject", "metric", "period", "region", "value", "unit", "estimate")
                          if k in r}
                state = "verified" if state == "doğrulandı" and all(
                    str(fields.get(k, "")).strip() for k in ("subject", "metric", "period", "region", "unit")
                ) and fields.get("value") is not None and r.get("source_record") else state
                yield ("table" if name == "pdf-tables.json" else "indicator", state,
                       r["source"], r.get("method", ""), "", r.get("source_record", ""), fields)


def build(folder, observations):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=folder)
    os.close(fd)
    try:
        with closing(sqlite3.connect(name)) as db:
            db.execute("CREATE TABLE docs(id TEXT PRIMARY KEY, kind, state, url, title, excerpt, locator, fields)")
            db.execute("CREATE VIRTUAL TABLE hits USING fts5(title, excerpt, locator, fields)")
            for record in rows(folder, Path(observations).resolve()):
                kind, state, url, title, excerpt, locator, fields = record
                if urlsplit(url).scheme not in ("https", "http") or not urlsplit(url).hostname:
                    continue
                fields = json.dumps(fields, ensure_ascii=False, sort_keys=True)
                key = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                cur = db.execute("INSERT OR IGNORE INTO docs VALUES(?,?,?,?,?,?,?,?)",
                                 (key, kind, state, url, title, excerpt, locator, fields))
                if cur.rowcount:
                    db.execute("INSERT INTO hits(rowid,title,excerpt,locator,fields) VALUES(?,?,?,?,?)",
                               (cur.lastrowid, title, excerpt, locator, fields))
            db.commit()
        os.replace(name, folder / INDEX)
    finally:
        Path(name).unlink(missing_ok=True)


def search(folder, query, verified_only=False, limit=10):
    words = re.findall(r"[^\W_]+", query, re.UNICODE)[:24]
    if not words:
        return []
    expr = " AND ".join('"' + word + '"' for word in words)
    uri = (Path(folder) / INDEX).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        matched = db.execute(
            "SELECT d.* FROM hits JOIN docs d ON d.rowid=hits.rowid WHERE hits MATCH ? "
            "AND (?=0 OR state='verified') ORDER BY bm25(hits), d.id LIMIT ?",
            (expr, int(verified_only), max(1, min(limit, 50))))
        return [dict(r) | {"fields": json.loads(r["fields"])} for r in matched]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    create = cmds.add_parser("build")
    create.add_argument("folder", type=Path)
    create.add_argument("--observations", type=Path, default=ROOT / "config/indicator_observations.json")
    find = cmds.add_parser("search")
    find.add_argument("folder", type=Path)
    find.add_argument("query")
    find.add_argument("--verified-only", action="store_true")
    args = parser.parse_args()
    if args.cmd == "build":
        build(args.folder, args.observations)
    else:
        print(json.dumps(search(args.folder, args.query, args.verified_only), ensure_ascii=False))


if __name__ == "__main__":
    main()
