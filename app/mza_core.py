"""Read-only MZA supervisor foundation; reuses the existing task graph."""
from app import master_orchestrator as orchestration
from app.engine_registry import registry

PROTECTED = frozenset({"approval", "publication", "live_verification"})

def inspect_engines():
    return {"engines": registry()["engines"], "mode": "advisory",
            "publish_enabled": False}

def plan_next(path, run):
    """Return a bounded, deterministic recommendation; never execute tools."""
    report = orchestration.report(path, run)
    ready = [step for step in report["ready"] if step not in PROTECTED]
    return {"run": run, "next_steps": ready[:3],
            "blocked": report["blocked"],
            "human_gate": [s for s in report["ready"] if s in PROTECTED],
            "complete": report["complete"], "mode": "advisory",
            "publish_enabled": False}
