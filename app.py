"""Veltrix analyst - Streamlit UI.   Run:  streamlit run app.py"""
from __future__ import annotations
import time
import streamlit as st
from veltrix.config import load_config, load_vocab
from veltrix.dashboard import figure_from_payload
from veltrix.ingest import ingest_all
from veltrix.llm import ExtractiveLLM, LLMError, get_llm
from veltrix.models import LEADERSHIP, STAFF, can_read
from veltrix.qa import build_engine
from veltrix.reports import build_pdf, build_xlsx, figures_table

st.set_page_config(page_title="Veltrix analyst", page_icon="📊", layout="wide")
cfg = load_config()


@st.cache_resource(show_spinner="Loading index and models...")
def get_engine():
    ingest_all(cfg, load_vocab(cfg), log=lambda *_: None)      # picks up new/changed files at start-up
    return build_engine(cfg)


engine = get_engine()
ss = st.session_state
ss.setdefault("turns", [])
ss.setdefault("history", [])
ss.setdefault("role", STAFF)

# ----------------------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("📊 Veltrix analyst")
    role_label = st.radio("Viewing as", ["Staff", "Leadership"], index=0 if ss.role == STAFF else 1,
                          help="Leadership can read restricted documents. Switching role clears the conversation.")
    role = LEADERSHIP if role_label == "Leadership" else STAFF
    if role != ss.role:                       # never carry a leadership conversation into a staff view
        ss.role, ss.turns, ss.history = role, [], []
        st.rerun()
    use_offline = st.checkbox("Offline extractive mode (no LLM)", value=cfg["llm"]["provider"] == "extractive",
                              help="Deterministic fallback that only restates figures and sources. Not a language model.")
    engine.llm = ExtractiveLLM() if use_offline else get_llm(cfg)
    st.caption(f"Model: {engine.llm.name} | Retrieval: {'hybrid (BM25 + dense)' if engine.retriever.tiers[role].mat is not None else 'BM25 only'}")
    st.divider()
    st.subheader("Documents you can read")
    for d in engine.retriever.docs.values():
        if can_read(role, d["access"]):
            tag = " 🔒" if d["access"] == LEADERSHIP else ""
            note = " - draft/superseded" if (d["status"] == "draft" or d["superseded_by"]) else ""
            st.markdown(f"- **{d['name']}**{tag}  \n  <small>{d['doc_date']} · {d['status']}{note}</small>", unsafe_allow_html=True)
    if role == LEADERSHIP:
        st.divider()
        st.subheader("Add or replace a document")
        up = st.file_uploader("PDF, Word or text", type=["pdf", "docx", "txt", "md"])
        acc = st.selectbox("Who may read it?", ["Leadership only (restricted)", "Everyone (staff + leadership)"])
        if up and st.button("Ingest"):
            folder = cfg.path("docs_dir") / (cfg["paths"]["restricted_folders"][0] if acc.startswith("Leadership") else "")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / up.name).write_bytes(up.getvalue())
            with st.spinner("Ingesting..."):
                rep = ingest_all(cfg, engine.vocab, log=lambda *_: None)
                engine.reload()
            d = next((x for x in rep["docs"] if x["doc_id"].endswith(up.name)), None)
            st.success(f"Ingested {up.name}.")
            for w in (d or {}).get("warnings", []):
                st.warning(w)

# ----------------------------------------------------------------------------- tabs
tab_chat, tab_dash, tab_report = st.tabs(["💬 Ask", "📈 Dashboard", "📄 Report"])


def render_result(res):
    for w in res.warnings:
        st.warning(w, icon="⚠️")
    if res.chart:
        st.plotly_chart(figure_from_payload(res.chart), width="stretch")
        st.caption("Chart sources: " + "; ".join(sorted({f"{s[0]} > {s[1]}" for s in res.chart["sources"]})))
    if res.sources:
        cited = [s for s in res.sources if s.get("cited")]
        with st.expander(f"Sources ({len(cited)} cited, {len(res.sources) - len(cited)} also retrieved)"):
            for s in res.sources:
                st.markdown(f"**[{s['id']}]** {'✅ cited' if s.get('cited') else '· retrieved'} - {s['label']}")
                st.caption(s["snippet"])
    t = res.timings
    st.caption(("⚡ cached · " if res.cached else "") + f"{t.get('total_ms', 0) / 1000:.1f}s total" +
               (f" (LLM {t['llm_ms'] / 1000:.1f}s)" if "llm_ms" in t else "") + (" · regenerated after a failed self-check" if res.retried else ""))


with tab_chat:
    if not ss.turns:
        st.info("Ask a question about the company documents, e.g. *How did revenue change from Q1 to Q2?* Follow-ups like *Why?* or *Chart it* work too.")
    for t in ss.turns:
        with st.chat_message("user"):
            st.write(t["question"])
        with st.chat_message("assistant"):
            st.markdown(t["result"].text)
            render_result(t["result"])
    q = st.chat_input("Ask about revenue, complaints, plans, suppliers...")
    if q:
        with st.chat_message("user"):
            st.write(q)
        with st.chat_message("assistant"):
            ph, buf, final = st.empty(), "", None
            try:
                for kind, val in engine.ask_stream(q, ss.role, ss.history):
                    if kind == "token":
                        buf += val; ph.markdown(buf + "▌")
                    elif kind == "reset":
                        buf = ""; ph.markdown("*Re-checking the answer...*")
                    else:
                        final = val
            except LLMError as e:
                st.error(str(e))
            if final:
                ph.markdown(final.text)
                render_result(final)
                ss.turns.append({"question": q, "result": final})
                ss.history += [{"role": "user", "content": q}, {"role": "assistant", "content": final.text}]

with tab_dash:
    comps = engine.facts.available_comparisons(ss.role)
    if not comps:
        st.info("No comparable figures found in the documents you can read.")
    else:
        pref = [("revenue", "region"), ("complaints", "cause")]
        ordered = [c for p in pref for c in comps if (c["metric"], c["dimension"]) == p] + \
                  [c for c in comps if (c["metric"], c["dimension"]) not in pref]
        # KPI tiles from the resolved (like-for-like) totals
        tiles = [c for c in ordered if c["total"]][:3]
        cols = st.columns(max(1, len(tiles)))
        for col, c in zip(cols, tiles):
            tot = c["total"]
            name = engine.vocab.metric_display.get(c["metric"], c["metric"])
            delta = f"{tot['pct']:+.1f}%" if tot["pct"] is not None else f"{tot['change']:+.1f} pp"
            col.metric(f"{name} ({c['p0']} → {c['p1']})", f"{tot['raw1']}", delta,
                       delta_color="inverse" if c["metric"] in engine.vocab.lower_is_better else "normal")
        st.divider()
        left, right = st.columns(2)
        for col, c in zip((left, right), ordered[:2]):
            with col:
                st.plotly_chart(figure_from_payload(engine.facts.chart_payload(c)), width="stretch")
                for n in engine.facts.chart_payload(c)["notes"]:
                    st.caption("ℹ️ Q1 uses the restated, like-for-like figures from the Q2 review (distributor incentives now deducted).")
                st.caption("Sources: " + "; ".join(sorted({f"{s[0]} > {s[1]}" for s in c["sources"]})))
        extra = ordered[2:]
        if extra:
            with st.expander("More charts"):
                for c in extra:
                    st.plotly_chart(figure_from_payload(engine.facts.chart_payload(c)), width="stretch")

with tab_report:
    if not ss.turns:
        st.info("Ask at least one question first. The report contains every answer in this conversation with its sources.")
    else:
        st.write(f"{len(ss.turns)} answer(s) will be included. Access level: **{role_label}**.")
        c1, c2 = st.columns(2)
        c1.download_button("⬇️ PDF report", build_pdf(ss.turns, ss.role, engine.llm.name),
                           file_name="veltrix_report.pdf", mime="application/pdf")
        c2.download_button("⬇️ Excel workbook", build_xlsx(ss.turns, ss.role, figures_table(engine.facts, ss.role)),
                           file_name="veltrix_report.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
