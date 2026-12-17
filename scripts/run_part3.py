"""Generate the Part 3 outputs with whatever LLM config.yaml points to.  python -m scripts.run_part3
Writes docs/part3_outputs.md with the raw, unedited answers (plus model name and timings)."""
import time
from veltrix.qa import build_engine

Q = [("1", "How did revenue change from Q1 to Q2, overall and by region?", "leadership"),
     ("2", "Did customer complaints improve? What drove the change?", "leadership"),
     ("3", "What is our plan for the East region?", "leadership"),
     ("4", "What is our market share in the South?", "leadership"),
     ("5", ["Which region grew fastest?", "Why?", "Chart it against the others"], "leadership"),
     ("6", "Is anything changing for the East warehouse?", "staff")]

e = build_engine()
out = [f"# Part 3 raw outputs\n\nModel: `{e.llm.name}`   Generated: {time.strftime('%Y-%m-%d %H:%M')}\n\nNothing below was edited by hand.\n"]
for num, qs, role in Q:
    out.append(f"\n## Q{num} (role: {role})\n")
    hist = []
    for q in ([qs] if isinstance(qs, str) else qs):
        r = e.ask(q, role, hist)
        hist += [{"role": "user", "content": q}, {"role": "assistant", "content": r.text}]
        out.append(f"**User:** {q}  \n*(interpreted as: {r.standalone})*\n\n```\n{r.text}\n```\n")
        if r.warnings: out.append("Warnings:\n" + "\n".join(f"- {w}" for w in r.warnings) + "\n")
        cited = [s for s in r.sources if s.get('cited')]
        if cited: out.append("Cited sources:\n" + "\n".join(f"- [{s['id']}] {s['label']}" for s in cited) + "\n")
        if r.chart: out.append(f"Chart produced: {r.chart['title']}\n")
        out.append(f"Time: {r.timings.get('total_ms', 0)/1000:.1f}s\n")
        print(f"Q{num}: {q} -> {r.timings.get('total_ms', 0)/1000:.1f}s")
    out.append("\n**My verdict:** _(write whether this is right, and why)_\n")
open("docs/part3_outputs.md", "w").write("\n".join(out))
print("written docs/part3_outputs.md")
