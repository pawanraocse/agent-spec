-- LL-012: drop the v1 retrieval tables, unused since v4 moved search to chunks/chunks_fts, and add
-- footprint_history: one row per day of what the harness costs a project (snapshot bytes, active
-- facts, database bytes, doc and total chunks), written by retention at sessionEnd and read by the
-- Memory page's footprint trend. Derived like every table here (DEC-04).
DROP TABLE IF EXISTS fts_docs;
DROP TABLE IF EXISTS fts_state;

CREATE TABLE IF NOT EXISTS footprint_history (
    ts             TEXT PRIMARY KEY,
    snapshot_bytes INTEGER NOT NULL DEFAULT 0,
    active_facts   INTEGER NOT NULL DEFAULT 0,
    db_bytes       INTEGER NOT NULL DEFAULT 0,
    doc_chunks     INTEGER NOT NULL DEFAULT 0,
    total_chunks   INTEGER NOT NULL DEFAULT 0
);
