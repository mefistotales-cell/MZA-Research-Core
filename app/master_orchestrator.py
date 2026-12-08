"""Persistent, fail-closed editorial task graph. No live engine execution or publishing."""
import sqlite3,json
from pathlib import Path
from contextlib import contextmanager

GRAPH={
"coverage":(), "source_discovery":("coverage",), "research":("source_discovery",),
"evidence":("research",), "site_inventory":(), "deduplication":("evidence","site_inventory"),
"memory":("deduplication",), "turkey_analysis":("memory",), "economics":("evidence","memory"),
"policy":("turkey_analysis","economics"), "synthesis":("policy",), "visuals":("synthesis","evidence"),
"charts":("economics","synthesis"), "calculators":("economics","synthesis"),
"series_links":("memory","synthesis"), "editorial":("synthesis","visuals","charts","calculators","series_links"),
"seo":("editorial",), "site_integrity":("seo","site_inventory"), "approval":("site_integrity",),
"publication":("approval",), "live_verification":("publication",), "archive":("live_verification",),
"feedback":("archive",)}
OPTIONAL={"visuals","charts","calculators","policy"}
@contextmanager
def db(path):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(path,timeout=20);c.row_factory=sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript("""CREATE TABLE IF NOT EXISTS orchestration_runs(id TEXT PRIMARY KEY, topic TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orchestration_steps(run TEXT REFERENCES orchestration_runs(id), step TEXT, state TEXT DEFAULT 'pending', evidence TEXT DEFAULT '', PRIMARY KEY(run,step));
        CREATE TABLE IF NOT EXISTS orchestration_audit(seq INTEGER PRIMARY KEY,run TEXT,step TEXT,state TEXT,evidence TEXT,actor TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);""")
        yield c;c.commit()
    except: c.rollback();raise
    finally:c.close()

def start(path,run,topic):
    if not run.strip() or not topic.strip():raise ValueError("Run and topic required")
    with db(path) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT OR IGNORE INTO orchestration_runs VALUES(?,?)",(run,topic))
        if c.execute("SELECT topic FROM orchestration_runs WHERE id=?",(run,)).fetchone()[0]!=topic:raise ValueError("Run topic mismatch")
        c.executemany("INSERT OR IGNORE INTO orchestration_steps(run,step) VALUES(?,?)",[(run,s) for s in GRAPH])

def report(path,run):
    with db(path) as c:
        states={r["step"]:r["state"] for r in c.execute("SELECT step,state FROM orchestration_steps WHERE run=?",(run,))}
    if not states:raise ValueError("Unknown run")
    ready=[s for s,deps in GRAPH.items() if states.get(s)=="pending" and all(states.get(d) in ("done","not_applicable") for d in deps)]
    missing=[s for s in GRAPH if states.get(s) not in ("done","not_applicable")]
    return {"states":states,"ready":ready,"missing":missing,"blocked":[s for s in missing if states.get(s) in ("blocked","failed")],"complete":not missing,"publication_ready":"publication" in ready}

def record(path,run,step,state,evidence,actor):
    if step not in GRAPH or state not in ("done","blocked","failed","not_applicable"):raise ValueError("Invalid step/state")
    if not evidence.strip() or not actor.strip():raise ValueError("Evidence and actor required")
    if state=="not_applicable" and step not in OPTIONAL:raise ValueError("Mandatory step")
    with db(path) as c:
        c.execute("BEGIN IMMEDIATE")
        states={r[0]:r[1] for r in c.execute("SELECT step,state FROM orchestration_steps WHERE run=?",(run,))}
        if step not in states or states[step] in ("done","not_applicable"):raise ValueError("Missing or finalized step")
        if any(states.get(d) not in ("done","not_applicable") for d in GRAPH[step]):raise ValueError("Prerequisites incomplete")
        c.execute("UPDATE orchestration_steps SET state=?,evidence=? WHERE run=? AND step=?",(state,evidence,run,step))
        c.execute("INSERT INTO orchestration_audit(run,step,state,evidence,actor) VALUES(?,?,?,?,?)",(run,step,state,evidence,actor))
