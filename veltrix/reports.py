"""Downloadable report: PDF (readable) and Excel (auditable), both carrying the sources for every answer."""
from __future__ import annotations
import io
from datetime import datetime
from xml.sax.saxutils import escape
import pandas as pd
from openpyxl.styles import Alignment, Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _turn_dict(t) -> dict:
    r = t["result"]
    return {"question": t["question"], "answer": r.text, "warnings": r.warnings, "sources": r.sources,
            "standalone": r.standalone, "timings": r.timings, "not_found": r.not_found}


def build_pdf(turns: list[dict], role: str, llm_name: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title="Veltrix analyst report")
    ss = getSampleStyleSheet()
    h1, h2 = ss["Heading1"], ss["Heading3"]
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10, textColor=colors.HexColor("#444444"))
    warn = ParagraphStyle("w", parent=body, backColor=colors.HexColor("#FEF3C7"), borderPadding=4, fontSize=8.5)
    els = [Paragraph("Veltrix analyst report", h1),
           Paragraph(f"Generated {datetime.now():%d %b %Y %H:%M} | Access level: {escape(role.title())} | Model: {escape(llm_name)}", small),
           Paragraph("Answers are generated from company documents and checked automatically; figures marked [Cn] were computed in code. "
                     "Verify any number against the cited source before external use.", small), Spacer(1, 8)]
    for i, t in enumerate(map(_turn_dict, turns), 1):
        els.append(Paragraph(f"Q{i}. {escape(t['question'])}", h2))
        for line in t["answer"].split("\n"):
            if line.strip():
                els.append(Paragraph(escape(line).replace("  ", "&nbsp;&nbsp;"), body))
        for w in t["warnings"]:
            els += [Spacer(1, 3), Paragraph("Warning: " + escape(w), warn)]
        cited = [s for s in t["sources"] if s.get("cited")] or t["sources"][:3]
        if cited:
            rows = [["Ref", "Source"]] + [[s["id"], Paragraph(escape(s["label"]), small)] for s in cited]
            tbl = Table(rows, colWidths=[14 * mm, 150 * mm])
            tbl.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5E7EB")),
                                     ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#9CA3AF")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            els += [Spacer(1, 4), tbl]
        els.append(Spacer(1, 10))
    doc.build(els)
    return buf.getvalue()


def build_xlsx(turns: list[dict], role: str, figures: pd.DataFrame | None) -> bytes:
    ts = [_turn_dict(t) for t in turns]
    answers = pd.DataFrame([{"#": i, "Question": t["question"], "Interpreted as": t["standalone"], "Answer": t["answer"],
                             "Warnings": " | ".join(t["warnings"]), "Seconds": round(t["timings"].get("total_ms", 0) / 1000, 1)} for i, t in enumerate(ts, 1)])
    sources = pd.DataFrame([{"Q#": i, "Ref": s["id"], "Cited in answer": "yes" if s.get("cited") else "retrieved only", "Source": s["label"],
                             "Excerpt": s["snippet"]} for i, t in enumerate(ts, 1) for s in t["sources"]])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        answers.to_excel(xw, sheet_name="Answers", index=False)
        sources.to_excel(xw, sheet_name="Sources", index=False)
        if figures is not None and not figures.empty:
            figures.to_excel(xw, sheet_name="Figures", index=False)
        pd.DataFrame({"Note": [f"Access level: {role}", f"Generated {datetime.now():%Y-%m-%d %H:%M}",
                               "Figures sheet = the resolved fact table (drafts/superseded versions excluded; restated values preferred for like-for-like).",
                               "Verify numbers against the cited source before external use."]}).to_excel(xw, sheet_name="About", index=False)
        for ws in xw.book.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    c.font = Font(name="Arial", size=10, bold=(c.row == 1))
                    c.alignment = Alignment(wrap_text=True, vertical="top")
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(70, max(12, max(len(str(c.value or "")) for c in col[:30]) * 0.9))
    return buf.getvalue()


def figures_table(fact_index, role: str) -> pd.DataFrame:
    """Resolved (draft-free) fact table visible to this role, for the Excel 'Figures' sheet."""
    v = fact_index.view(role)
    if v.empty:
        return v
    v = v[~v.superseded]
    return v[["metric", "dimension", "entity", "period", "value", "unit", "restated", "doc_name", "section", "page"]].rename(
        columns={"doc_name": "source_document", "restated": "restated_figure"}).sort_values(["metric", "dimension", "period", "entity"], na_position="first")
