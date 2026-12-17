from __future__ import annotations
from pathlib import Path
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from ..models import Block, ParsedDoc


def _heading_level(p: Paragraph) -> int | None:
    name = (p.style.name or "").lower() if p.style is not None else ""
    if name == "title":
        return 1
    if name.startswith("heading"):
        digits = "".join(c for c in name if c.isdigit())
        return int(digits) if digits else 2
    # fallback for documents that fake headings with bold short lines
    runs = [r for r in p.runs if r.text.strip()]
    if runs and all(r.bold for r in runs) and len(p.text.strip()) < 80 and not p.text.strip().endswith("."):
        return 2
    return None


def parse_docx(path: Path) -> ParsedDoc:
    doc = Document(str(path))
    blocks: list[Block] = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            text = p.text.strip()
            if not text:
                continue
            lvl = _heading_level(p)
            blocks.append(Block("heading", text, level=lvl) if lvl else Block("para", text))
        elif tag == "tbl":
            t = Table(child, doc)
            rows = [[c.text.strip() for c in r.cells] for r in t.rows]
            rows = [r for r in rows if any(r)]
            if rows:
                blocks.append(Block("table", rows=rows))
    cp = doc.core_properties
    return ParsedDoc(blocks, {"core_title": cp.title, "created": cp.created, "modified": cp.modified})
