-- LL-018: edges from memory to code. Derived like every table (DEC-04): `ingest --what memory`
-- reloads them from .agent-spec/memory/links.json, which agent-spec-memory.py builds from the fact
-- and snapshot files (`links`, `hygiene`, or on demand by the digest).
--
-- item_kind: fact | section. item_id: a fact id, or a snapshot section heading.
-- edge: mentions (the text names a repository file) | source (a fact's `source:` path)
--       | derived (fact -> the snapshot section it was promoted from) | addresses (review category).
-- target: a repository path, a section heading or a category, by edge.
-- where_path: the file holding the item (fact file, live snapshot or an archive file).
CREATE TABLE memory_links (
    item_kind  TEXT NOT NULL,
    item_id    TEXT NOT NULL,
    edge       TEXT NOT NULL,
    target     TEXT NOT NULL,
    where_path TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (item_kind, item_id, where_path, edge, target)
);
CREATE INDEX idx_memory_links_target ON memory_links(edge, target);
