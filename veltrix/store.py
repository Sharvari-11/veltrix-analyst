"""SQLite persistence (docs, chunks, facts). One file, zero servers. Swap for Postgres/pgvector by reimplementing
this one class - nothing else touches SQL."""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs(
  doc_id TEXT PRIMARY KEY, name TEXT, sha256 TEXT, title TEXT, doc_type TEXT, doc_date TEXT, date_conf REAL,
  period TEXT, fy TEXT, status TEXT, topic_key TEXT, superseded_by TEXT, updates TEXT,
  access TEXT, access_reason TEXT, basis_notes TEXT, flags TEXT, report TEXT);
CREATE TABLE IF NOT EXISTS chunks(
  chunk_id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, ordinal INTEGER, section TEXT, page INTEGER, kind TEXT,
  text TEXT, index_text TEXT, flags TEXT, embedding BLOB);
CREATE TABLE IF NOT EXISTS facts(
  fact_id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, chunk_id INTEGER, section TEXT, page INTEGER,
  metric TEXT, metric_raw TEXT, dimension TEXT, entity TEXT, entity_raw TEXT, period TEXT, value REAL, raw TEXT,
  unit TEXT, is_total INTEGER, restated INTEGER, kind TEXT, normalized INTEGER);
CREATE INDEX IF NOT EXISTS ix_chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS ix_facts_metric ON facts(metric);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---- writes
    def delete_doc(self, doc_id: str):
        for t in ("chunks", "facts", "docs"):
            self.db.execute(f"DELETE FROM {t} WHERE doc_id=?", (doc_id,))
        self.db.commit()

    def add_doc(self, d: dict):
        d = {**d, "basis_notes": json.dumps(d.get("basis_notes", [])), "flags": json.dumps(d.get("flags", {})),
             "report": json.dumps(d.get("report", {}))}
        cols = ",".join(d)
        self.db.execute(f"INSERT OR REPLACE INTO docs({cols}) VALUES({','.join('?' * len(d))})", list(d.values()))

    def add_chunk(self, doc_id, ordinal, section, page, kind, text, index_text, flags) -> int:
        cur = self.db.execute(
            "INSERT INTO chunks(doc_id,ordinal,section,page,kind,text,index_text,flags) VALUES(?,?,?,?,?,?,?,?)",
            (doc_id, ordinal, section, page, kind, text, index_text, json.dumps(flags)))
        return cur.lastrowid

    def add_fact(self, doc_id, chunk_id, f):
        self.db.execute(
            "INSERT INTO facts(doc_id,chunk_id,section,page,metric,metric_raw,dimension,entity,entity_raw,period,value,raw,unit,is_total,restated,kind,normalized)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (doc_id, chunk_id, f.section, f.page, f.metric, f.metric_raw, f.dimension, f.entity, f.entity_raw, f.period,
             f.value, f.raw, f.unit, int(f.is_total), int(f.restated), f.kind, int(f.normalized)))

    def set_embedding(self, chunk_id: int, blob: bytes):
        self.db.execute("UPDATE chunks SET embedding=? WHERE chunk_id=?", (blob, chunk_id))

    def update_doc_fields(self, doc_id: str, **kw):
        sets = ",".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE docs SET {sets} WHERE doc_id=?", [*kw.values(), doc_id])

    def commit(self):
        self.db.commit()

    # ---- reads
    def docs(self) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT * FROM docs ORDER BY doc_date, doc_id"):
            d = dict(r)
            for k in ("basis_notes", "flags", "report"):
                d[k] = json.loads(d[k]) if d[k] else ({} if k != "basis_notes" else [])
            out.append(d)
        return out

    def doc_hashes(self) -> dict[str, str]:
        return {r["doc_id"]: r["sha256"] for r in self.db.execute("SELECT doc_id, sha256 FROM docs")}

    def chunks(self) -> list[dict]:
        rows = []
        for r in self.db.execute("SELECT * FROM chunks ORDER BY chunk_id"):
            d = dict(r)
            d["flags"] = json.loads(d["flags"]) if d["flags"] else []
            rows.append(d)
        return rows

    def facts(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM facts")]

    def version(self) -> str:
        """Changes whenever any document/chunk changes. Used as the cache key so stale answers never survive a re-ingest."""
        r = self.db.execute("SELECT COUNT(*), COALESCE(MAX(chunk_id),0) FROM chunks").fetchone()
        h = self.db.execute("SELECT group_concat(sha256) FROM docs").fetchone()[0] or ""
        return f"{r[0]}-{r[1]}-{hash(h) & 0xffffffff:x}"
