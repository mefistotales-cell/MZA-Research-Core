"""MZA research requests: durable proposal registry using existing orchestration graph.
No automatic engine execution, publication or modification of the shared archive.
"""
import hashlib
import re
import unicodedata
from app import master_orchestrator as graph
from app.mza_core import plan_next

def propose(path, topic):
    """Idempotent proposal; the existing SQLite graph owns its state."""
    if not isinstance(topic, str):
        raise ValueError("Konu metin olmalı")
    topic = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", topic)).strip()
    if not 3 <= len(topic) <= 240 or any(unicodedata.category(c).startswith("C") for c in topic):
        raise ValueError("Konu uzunluğu veya karakterleri geçersiz")
    run = "mza-" + hashlib.sha256(topic.encode("utf-8")).hexdigest()[:32]
    graph.start(path, run, topic)
    return {"id": run, "topic": topic, "mode": "proposal_only",
            "executed": False, **plan_next(path, run)}

def inspect(path, run):
    if not re.fullmatch(r"mza-[a-f0-9]{32}", run):
        raise ValueError("Geçersiz MZA görev kimliği")
    return plan_next(path, run)
