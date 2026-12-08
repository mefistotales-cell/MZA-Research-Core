KNOWLEDGE_DDL = ("CREATE TABLE IF NOT EXISTS knowledge_entries (kind VARCHAR, key VARCHAR, digest VARCHAR, payload JSON, "
       "sources JSON, origin VARCHAR, recorded DATE, PRIMARY KEY(kind, key, digest))")

LEDGER_DDL = ("CREATE TABLE IF NOT EXISTS run_ledger (run_id VARCHAR, ts TIMESTAMP, summary JSON, failed_sources JSON, "
       "PRIMARY KEY(run_id))")

