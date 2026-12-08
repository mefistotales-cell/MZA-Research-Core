"""Independent read-only API for MZA. Serve only an atomically refreshed archive snapshot."""
import os
import json
import secrets
from pathlib import Path
from contextlib import contextmanager
import duckdb
from fastapi import FastAPI, Depends, Header, HTTPException, Query
from app.engine_registry import registry

app = FastAPI(title="MZA AgroEngine read bridge", docs_url=None, redoc_url=None, openapi_url=None)

def auth(x_mza_token: str = Header(default="")):
    token = os.environ.get("MZA_READ_TOKEN", "")
    if len(token) < 40 or not secrets.compare_digest(token.encode(), x_mza_token.encode()):
        raise HTTPException(401, "Yetki gerekli")

@contextmanager
def archive():
    path = os.environ.get("MZA_ARCHIVE_SNAPSHOT")
    if not path or not Path(path).is_file():
        raise HTTPException(503, "Bilgi hazinesi kopyası hazır değil")
    try:
        db = duckdb.connect(path, read_only=True, config={"threads": "1", "memory_limit": "256MB"})
    except duckdb.Error:
        raise HTTPException(503, "Bilgi hazinesi şu anda okunamıyor")
    try:
        yield db
    except duckdb.Error:
        raise HTTPException(503, "Arşiv sorgusu tamamlanamadı")
    finally:
        db.close()

def tables(db):
    return {r[0] for r in db.execute("SHOW TABLES").fetchall()}

def decode(v):
    return json.loads(v) if isinstance(v, str) else v

@app.get("/v1/status", dependencies=[Depends(auth)])
def status():
    with archive() as db:
        names = tables(db)
        latest = db.execute("SELECT run_id, ts, summary FROM run_ledger ORDER BY ts DESC LIMIT 1").fetchone() if "run_ledger" in names else None
        server = db.execute("SELECT ts, status, news_items, code_version, resources, received_at FROM server_runs ORDER BY ts DESC LIMIT 1").fetchone() if "server_runs" in names else None
        return {"mode": "read_only_snapshot", "publish_enabled": False,
                "knowledge_versions": db.execute("SELECT count(*) FROM knowledge_entries").fetchone()[0] if "knowledge_entries" in names else None,
                "last_run": {"id": latest[0], "at": str(latest[1]), "summary": decode(latest[2])} if latest else None,
                "last_server_run": {"at": server[0], "status": server[1], "news_items": server[2], "version": server[3], "resources": decode(server[4]), "received_at": str(server[5])} if server else None}

@app.get("/v1/engines", dependencies=[Depends(auth)])
def engines():
    return {"mode": "registry_not_live_health", "engines": registry()["engines"]}

@app.get("/v1/knowledge", dependencies=[Depends(auth)])
def knowledge(q: str = Query(min_length=2, max_length=160), limit: int = Query(default=5, ge=1, le=20)):
    q = q.strip()
    if len(q) < 2:
        raise HTTPException(422, "Arama terimi gerekli")
    with archive() as db:
        if "knowledge_entries" not in tables(db):
            raise HTTPException(503, "Bilgi tablosu henüz hazır değil")
        rows = db.execute("""
            SELECT kind, key, digest, payload, sources, origin, recorded
            FROM knowledge_entries
            WHERE contains(lower(key || ' ' || CAST(payload AS VARCHAR)), lower(?))
              AND kind NOT IN ('editor_correction', 'source_reliability')
            ORDER BY recorded DESC, key, digest LIMIT ?
            """, [q, limit]).fetchall()
        return {"mode": "read_only_snapshot", "query": q,
                "results": [{"kind": r[0], "key": r[1], "version": r[2], "payload": decode(r[3]),
                             "sources": decode(r[4]), "origin": r[5], "recorded": str(r[6])} for r in rows]}
