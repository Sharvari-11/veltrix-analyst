"""Run the golden set and report the three headline measures + hard safety checks.
    python -m eval.run_eval                 # uses llm settings from config.yaml
    python -m eval.run_eval --offline       # deterministic extractive mode (plumbing check only)
"""
from __future__ import annotations
import argparse
import json
import re
import statistics
import time
from pathlib import Path
import yaml
from veltrix.llm import ExtractiveLLM, LLMError
from veltrix.qa import build_engine

ROOT = Path(__file__).resolve().parent


def run(offline: bool = False, engine=None) -> dict:
    engine = engine or build_engine()
    if offline:
        engine.llm = ExtractiveLLM()
    cases = yaml.safe_load((ROOT / "golden.yaml").read_text())
    rows = []
    for c in cases:
        t0 = time.perf_counter()
        try:
            res = engine.ask(c["question"], c["role"], [])
        except LLMError as e:
            rows.append({"id": c["id"], "error": str(e)}); continue
        secs = time.perf_counter() - t0
        ans = res.text
        miss = [m for m in c.get("must_contain", []) if not re.search(re.escape(m), ans, re.I)]
        leaks = [p for p in c.get("must_not_match", []) if re.search(p, ans)]
        cited = {d for s in res.sources if s.get("cited") for d in s["docs"]}
        exp = set(c.get("expected_docs", []))
        cite_ok = (not exp) or bool(cited & exp)
        no_bad_numbers = not res.verification.get("ungrounded_numbers")
        warn_ok = all(any(w.lower() in x.lower() for x in res.warnings) for w in c.get("expect_warning_contains", []))
        rows.append({"id": c["id"], "question": c["question"], "role": c["role"], "answer": ans, "missing": miss, "forbidden_hits": leaks,
                     "fact_ok": not miss and not leaks, "citation_ok": cite_ok and no_bad_numbers, "warning_ok": warn_ok,
                     "seconds": round(secs, 2), "cited_docs": sorted(cited), "rubric": c.get("rubric")})
    ok = [r for r in rows if "error" not in r]
    secs = sorted(r["seconds"] for r in ok)
    pct = lambda p: secs[min(len(secs) - 1, int(round(p * (len(secs) - 1))))] if secs else None
    summary = {"llm": engine.llm.name, "n": len(rows), "errors": len(rows) - len(ok),
               "fact_accuracy": sum(r["fact_ok"] for r in ok) / max(1, len(ok)),
               "citation_accuracy": sum(r["citation_ok"] for r in ok) / max(1, len(ok)),
               "warning_checks": sum(r["warning_ok"] for r in ok) / max(1, len(ok)),
               "latency_p50_s": pct(0.5), "latency_p95_s": pct(0.95),
               "under_10s": sum(s <= 10 for s in secs) / max(1, len(secs)),
               "restricted_leaks": sum(1 for r in ok if r["role"] == "staff" and r["forbidden_hits"])}
    return {"summary": summary, "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    out = run(a.offline)
    s = out["summary"]
    print(f"\nModel: {s['llm']}   questions: {s['n']}   errors: {s['errors']}")
    for r in out["rows"]:
        if "error" in r:
            print(f"  {r['id']:<4} ERROR {r['error']}"); continue
        flag = "PASS" if r["fact_ok"] and r["citation_ok"] and r["warning_ok"] else "FAIL"
        extra = (f" missing={r['missing']}" if r["missing"] else "") + (f" FORBIDDEN={r['forbidden_hits']}" if r["forbidden_hits"] else "") + \
                ("" if r["citation_ok"] else " citation/grounding") + ("" if r["warning_ok"] else " warning-missing")
        print(f"  {r['id']:<4} {flag}  {r['seconds']:>5.1f}s  {r['question'][:58]}{extra}")
    print(f"\nFact accuracy      : {s['fact_accuracy']:.0%}\nCitation accuracy  : {s['citation_accuracy']:.0%}\n"
          f"Latency p50 / p95  : {s['latency_p50_s']}s / {s['latency_p95_s']}s   (<=10s: {s['under_10s']:.0%})\nStaff leaks        : {s['restricted_leaks']}")
    res_dir = ROOT / "results"; res_dir.mkdir(exist_ok=True)
    (res_dir / f"eval_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
