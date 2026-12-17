"""Incremental ingestion:  python -m veltrix.ingest [--rebuild]
New / changed files (by SHA-256) are re-processed, deleted files are purged, unchanged files are skipped.
Dropping a corrected file into data/docs and re-running this is the entire 'add a document' workflow."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
import numpy as np
import yaml
from .chunking import chunk_blocks, index_text
from .config import Config, Vocab, load_config, load_vocab
from .embeddings import get_embedder
from .facts import basis_notes, check_totals, facts_from_prose, facts_from_table
from .metadata import (MONTHS, decide_access, extract_date, extract_doc_type, extract_period, extract_status,
                       extract_title, full_text, topic_key)
from .parsers import SUPPORTED, parse_file
from .safety import claim_hits, injection_hits
from .store import Store

_STATUS_RANK = {"final": 2, "unspecified": 1, "draft": 0}
_FURTHER = re.compile(r"\bfurther to (?:our|the|my)?\s*(\w+)\s+(note|memo|report|update|review|plan)\b", re.I)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def process_file(path: Path, rel: Path, store: Store, cfg: Config, vocab: Vocab, overrides: dict) -> dict:
    parsed = parse_file(path)
    text = full_text(parsed)
    ov = overrides.get(rel.as_posix(), {}) or {}
    warnings: list[str] = []
    title, title_conf = extract_title(parsed, path.name)
    d, date_conf, date_how = extract_date(text, path.stat().st_mtime)
    if ov.get("title"):
        title, title_conf = ov["title"], 1.0
    if ov.get("doc_date"):
        d, date_conf, date_how = __import__("datetime").date.fromisoformat(str(ov["doc_date"])), 1.0, "override"
    status = ov.get("status") or extract_status(text, path.name)
    period, fy = extract_period(text, title)
    access, why, aw = decide_access(rel, text, cfg["paths"]["restricted_folders"], ov)
    warnings += aw
    if date_conf < 0.5:
        warnings.append(f"Low-confidence document date ({date_how}). Add `doc_date` to overrides.yaml if wrong.")
    if title_conf < 0.5:
        warnings.append("Low-confidence title (fell back to file name).")

    doc_id = rel.as_posix()
    chunks = chunk_blocks(parsed.blocks, title, cfg["chunking"]["max_chars"])
    n_tables = n_facts = 0
    flags_doc = {"injection": [], "claims": []}
    unnormalized: set[str] = set()
    all_fact_warn: list[str] = []
    for i, ch in enumerate(chunks):
        flags = []
        inj, clm = injection_hits(ch.text), claim_hits(ch.text)
        if inj:
            flags.append({"type": "injection", "sentences": inj})
            flags_doc["injection"] += inj
        if clm:
            flags.append({"type": "unverified_claim", "sentences": clm})
            flags_doc["claims"] += clm
        cid = store.add_chunk(doc_id, i, ch.section, ch.page, ch.kind, ch.text,
                              index_text(title, d.isoformat(), ch.section, ch.text), flags)
        facts = []
        if ch.kind == "table":
            n_tables += 1
            facts = facts_from_table(ch.table_rows, ch.section, vocab, fy, group0=i * 100)
        elif not inj:                       # never mine facts from chunks that contain injected instructions
            facts = facts_from_prose(ch.text, vocab, fy, group0=i * 100 + 50)
        for f in facts:
            f.section, f.page = ch.section, ch.page
            store.add_fact(doc_id, cid, f)
            if not f.normalized:
                unnormalized.add(f.metric_raw)
        n_facts += len(facts)
        all_fact_warn += check_totals(facts)
    if unnormalized:
        warnings.append("Metric names not in vocab.yaml (kept as written): " + ", ".join(sorted(unnormalized)))
    warnings += all_fact_warn
    if flags_doc["injection"]:
        warnings.append("Contains text addressed to AI assistants; it will be ignored and surfaced to users.")
    if flags_doc["claims"]:
        warnings.append("Contains unverified comparative/marketing claims; answers must label them as claims.")
    if status == "draft":
        warnings.append("Draft document: down-ranked and excluded from computed figures once a final version exists.")

    store.add_doc(dict(doc_id=doc_id, name=path.name, sha256=_sha(path), title=title, doc_type=extract_doc_type(title),
                       doc_date=d.isoformat(), date_conf=date_conf, period=period, fy=fy, status=status,
                       topic_key=topic_key(title, period), superseded_by=None, updates=None, access=access,
                       access_reason=why, basis_notes=[n for ch in chunks if ch.kind == 'text' for n in basis_notes(ch.text)], flags=flags_doc,
                       report=dict(warnings=warnings, chunks=len(chunks), tables=n_tables, facts=n_facts)))
    return {"doc": doc_id, "warnings": warnings}


def link_versions(store: Store) -> list[str]:
    """Global pass: group re-issues/drafts of the same document, and link 'further to our X note' updates."""
    notes: list[str] = []
    docs = store.docs()
    for d in docs:
        store.update_doc_fields(d["doc_id"], superseded_by=None, updates=None)
    groups: dict[str, list[dict]] = {}
    for d in docs:
        groups.setdefault(d["topic_key"], []).append(d)
    for key, g in groups.items():
        if len(g) < 2:
            continue
        g.sort(key=lambda d: (_STATUS_RANK.get(d["status"], 1), d["doc_date"]), reverse=True)
        head = g[0]
        if (_STATUS_RANK.get(g[1]["status"], 1), g[1]["doc_date"]) == (_STATUS_RANK.get(head["status"], 1), head["doc_date"]):
            notes.append(f"Ambiguous versions of '{head['title']}': {head['name']} and {g[1]['name']} have the same status and date - review.")
        for other in g[1:]:
            store.update_doc_fields(other["doc_id"], superseded_by=head["doc_id"])
    # explicit "Further to our March note" references (needs the document text, read from its first chunk)
    by_month = {}
    for d in docs:
        by_month.setdefault(int(d["doc_date"][5:7]), []).append(d)
    for d in docs:
        row = store.db.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY ordinal", (d["doc_id"],)).fetchall()
        m = _FURTHER.search(" ".join(r[0] for r in row))
        if m and m.group(1).lower() in MONTHS:
            cands = [c for c in by_month.get(MONTHS[m.group(1).lower()], []) if c["doc_id"] != d["doc_id"] and c["doc_date"] < d["doc_date"]]
            if cands:
                store.update_doc_fields(d["doc_id"], updates=cands[0]["doc_id"])
    store.commit()
    return notes


def embed_missing(store: Store, cfg: Config) -> str:
    emb = get_embedder(cfg)
    if emb is None:
        return "embeddings disabled in config: BM25-only retrieval"
    if not emb.available:
        return f"embedding model unavailable ({emb.error}): BM25-only retrieval"
    rows = store.db.execute("SELECT chunk_id, index_text FROM chunks WHERE embedding IS NULL").fetchall()
    if rows:
        vecs = emb.encode([r["index_text"] for r in rows])
        for r, v in zip(rows, vecs):
            store.set_embedding(r["chunk_id"], v.astype(np.float32).tobytes())
        store.commit()
    return f"embedded {len(rows)} new chunks with {emb.model_name}"


def ingest_all(cfg: Config, vocab: Vocab, rebuild: bool = False, log=print) -> dict:
    store = Store(cfg.path("db_path"))
    docs_dir = cfg.path("docs_dir")
    ov_path = cfg.path("overrides")
    overrides = (yaml.safe_load(ov_path.read_text()) or {}) if ov_path.exists() else {}
    if rebuild:
        for d in list(store.doc_hashes()):
            store.delete_doc(d)
    known = store.doc_hashes()
    on_disk = {}
    for p in sorted(docs_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith("."):
            on_disk[p.relative_to(docs_dir).as_posix()] = p
    summary = {"added": [], "updated": [], "removed": [], "unchanged": [], "failed": []}
    for doc_id in set(known) - set(on_disk):
        store.delete_doc(doc_id); summary["removed"].append(doc_id)
    for doc_id, p in on_disk.items():
        h = _sha(p)
        if known.get(doc_id) == h:
            summary["unchanged"].append(doc_id); continue
        if doc_id in known:
            store.delete_doc(doc_id)
        try:
            process_file(p, p.relative_to(docs_dir), store, cfg, vocab, overrides)
            summary["updated" if doc_id in known else "added"].append(doc_id)
        except Exception as e:  # one bad file must never block the rest
            summary["failed"].append((doc_id, f"{type(e).__name__}: {e}"))
        store.commit()
    summary["version_notes"] = link_versions(store)
    summary["embeddings"] = embed_missing(store, cfg)
    report = {"summary": {k: v for k, v in summary.items()}, "docs": []}
    for d in store.docs():
        report["docs"].append({k: d[k] for k in ("doc_id", "title", "doc_type", "doc_date", "status", "period", "access",
                               "access_reason", "superseded_by", "updates")} | d["report"])
    out = cfg.path("db_path").with_name("ingest_report.json")
    out.write_text(json.dumps(report, indent=2, default=str))
    log(f"Ingest: +{len(summary['added'])} new, ~{len(summary['updated'])} updated, -{len(summary['removed'])} removed, "
        f"={len(summary['unchanged'])} unchanged, {len(summary['failed'])} failed | {summary['embeddings']}")
    for d in report["docs"]:
        log(f"  [{d['access'][:4].upper()}] {d['doc_id']:<44} {d['status']:<11} {d['doc_date']}  chunks={d['chunks']} tables={d['tables']} facts={d['facts']}"
            + (f"  -> superseded by {d['superseded_by']}" if d["superseded_by"] else "")
            + (f"  -> updates {d['updates']}" if d["updates"] else ""))
        for w in d["warnings"]:
            log(f"      ! {w}")
    for n in summary["version_notes"]:
        log(f"  ! {n}")
    for f in summary["failed"]:
        log(f"  FAILED {f[0]}: {f[1]}")
    store.db.close()
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Ingest documents from data/docs into the local index.")
    ap.add_argument("--rebuild", action="store_true", help="drop everything and re-ingest from scratch")
    ap.add_argument("--config", default=None)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    ingest_all(cfg, load_vocab(cfg), rebuild=a.rebuild)


if __name__ == "__main__":
    main()
