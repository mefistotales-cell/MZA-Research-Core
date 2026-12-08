# MZA archive refresh pilot
Run as the same dedicated service user that reads the snapshot. The source MUST be an immutable, completed archive export, obtained after the existing single writer closes it. WAL/stat checks are additional safeguards, not a replacement for that contract.
python -m app.mza_snapshot /path/to/completed-export.duckdb /path/to/mza/snapshot.duckdb
Set MZA_ARCHIVE_SNAPSHOT to the latter. Validation precedes atomic replacement; failure retains the previous snapshot. No writes to main/data or active database. Use restricted directory permissions and monitor age from last_run and last_server_run; old data must not be presented as live.
No scheduler or live service was installed by this change. Integrate refresh after the existing completed archive transfer, then verify authenticated API access and Worker end-to-end before promotion.
