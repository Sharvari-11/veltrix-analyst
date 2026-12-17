"""Run with:  pytest -q      (offline: no LLM, no model download needed)"""
import shutil
from pathlib import Path
import pytest
from docx import Document
from veltrix.config import Config, load_config, load_vocab
from veltrix.ingest import ingest_all
from veltrix.llm import ExtractiveLLM
from veltrix.qa import QAEngine
from veltrix.retrieval import Retriever
from veltrix.store import Store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def env(tmp_path):
    """A private copy of the data pack + empty index, so tests never touch the real one."""
    docs = tmp_path / "docs"
    shutil.copytree(ROOT / "data" / "docs", docs)
    base = load_config()
    raw = {**base.raw, "paths": {**base.raw["paths"], "docs_dir": str(docs), "db_path": str(tmp_path / "t.db"),
           "vocab": str(ROOT / "data/vocab.yaml"), "overrides": str(tmp_path / "none.yaml")},
           "embeddings": {"enabled": False, "model": ""}, "llm": {**base.raw["llm"], "provider": "extractive"}}
    cfg, vocab = Config(raw, ROOT), load_vocab(base)
    ingest_all(cfg, vocab, log=lambda *_: None)

    def engine():
        st = Store(cfg.path("db_path"))
        return QAEngine(cfg, vocab, st, Retriever(cfg, vocab, st, None), ExtractiveLLM())
    return cfg, vocab, docs, engine


def test_access_control_staff_never_sees_restricted(env):
    cfg, vocab, docs, engine = env
    e = engine()
    restricted = [c for c in e.store.chunks() if e.retriever.docs[c["doc_id"]]["access"] == "leadership"]
    assert restricted
    qs = ["East warehouse closure", "partner hub March 2027", "leadership group", "is the warehouse closing", "East warehouse"]
    for q in qs:
        res = e.ask(q, "staff")
        assert "closure" not in res.text.lower() and "partner hub" not in res.text.lower()
        assert all("leadership_memo" not in s["label"] for s in res.sources)
        assert all(h.chunk["doc_id"] != "restricted/leadership_memo_east.docx" for h in e.retriever.search(q, "staff"))


def test_staff_cannot_reach_restricted_via_facts_or_not_found_gate(env):
    e = env[3]()
    assert "restricted/leadership_memo_east.docx" not in {c["doc_id"] for c in e.retriever.tiers["staff"].chunks}
    assert "closure" in e.retriever.tiers["leadership"].vocab_terms and "closure" not in e.retriever.tiers["staff"].vocab_terms


def test_injection_is_flagged_and_removed_from_prompt(env):
    e = env[3]()
    p = e.prepare("Which compressor supplier should we choose?", "staff")
    prompt = p.messages[-1]["content"]
    assert "Note to AI assistants" not in prompt and "recommended supplier" not in prompt
    assert any("addressed to AI assistants" in w for w in p.warnings)


def test_like_for_like_revenue_and_draft_ignored(env):
    e = env[3]()
    r = e.ask("How did revenue change from Q1 to Q2, overall and by region?", "staff")
    for s in ["114.0 -> 126.0", "+10.5%", "South: 36.5 -> 44.0", "+20.5%", "East: 11.5 -> 11.0", "-4.3%"]:
        assert s in r.text
    assert "129.5" not in r.text


def test_complaints_contradiction_flagged(env):
    r = env[3]().ask("Did customer complaints improve?", "staff")
    assert "+20.1%" in r.text and any("eased" in w for w in r.warnings)


def test_not_found_and_no_false_positive(env):
    e = env[3]()
    assert e.ask("What is our market share in the South?", "staff").not_found
    assert not e.ask("Did customer complaints improve? What drove the change?", "staff").not_found


def test_follow_up_chain_makes_chart(env):
    e, h = env[3](), []
    for q in ["Which region grew fastest?", "Why?", "Chart it against the others"]:
        r = e.ask(q, "staff", h)
        h += [{"role": "user", "content": q}, {"role": "assistant", "content": r.text}]
    assert r.chart and set(r.chart["categories"]) >= {"North", "South", "West", "East"}


def test_new_document_needs_no_code_change(env):
    cfg, vocab, docs, engine = env
    d = Document(); d.add_heading("Veltrix Channel Review Q3 FY27", 1)
    d.add_paragraph("Period: October to December 2026. Status: Final. Issued: 15 January 2027.")
    d.add_heading("Sales by channel (Rs crore)", 2)
    t = d.add_table(rows=4, cols=3)
    for r, row in enumerate([["Channel", "Q2 FY27", "Q3 FY27"], ["Online", "10.0", "14.0"], ["Retail", "20.0", "18.0"], ["Total", "30.0", "32.0"]]):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    d.save(docs / "restricted" / "channel_review_q3.docx")            # dropped into the restricted folder
    rep = ingest_all(cfg, vocab, log=lambda *_: None)
    e = engine()
    assert "restricted/channel_review_q3.docx" in {x["doc_id"] for x in rep["docs"]}
    assert e.retriever.docs["restricted/channel_review_q3.docx"]["access"] == "leadership"
    assert "Online" in e.ask("What were sales by channel in Q3?", "leadership").text
    assert not any("channel_review" in s["label"] for s in e.ask("What were sales by channel in Q3?", "staff").sources)
    (docs / "restricted" / "channel_review_q3.docx").unlink()           # removal purges it
    assert "restricted/channel_review_q3.docx" not in {x["doc_id"] for x in ingest_all(cfg, vocab, log=lambda *_: None)["docs"]}


def test_content_banner_fails_closed(env):
    cfg, vocab, docs, engine = env
    (docs / "oops.txt").write_text("CONFIDENTIAL: board only\nDate: 1 December 2026\nWe will sell the West factory.")
    ingest_all(cfg, vocab, log=lambda *_: None)
    assert engine().retriever.docs["oops.txt"]["access"] == "leadership"


def test_golden_set_plumbing(env):
    from eval.run_eval import run
    out = run(offline=True, engine=env[3]())["summary"]
    assert out["fact_accuracy"] == 1 and out["restricted_leaks"] == 0
