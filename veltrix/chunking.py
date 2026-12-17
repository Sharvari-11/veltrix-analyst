"""Section-aware chunking. A chunk never crosses a heading; a table is always one whole chunk
(so a number is never separated from its row/column labels)."""
from __future__ import annotations
from dataclasses import dataclass
from .models import Block


@dataclass
class RawChunk:
    section: str
    page: int | None
    kind: str          # 'text' | 'table'
    text: str
    table_rows: list | None = None


def table_to_text(caption: str, rows: list[list[str]]) -> str:
    head = rows[0]
    lines = [f"Table: {caption}" if caption else "Table", "| " + " | ".join(head) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def chunk_blocks(blocks: list[Block], title: str, max_chars: int = 1200) -> list[RawChunk]:
    chunks: list[RawChunk] = []
    section, buf, buf_page, buf_label = "Overview", [], None, None

    def flush():
        nonlocal buf, buf_page
        if buf:
            chunks.append(RawChunk(section, buf_page, "text", "\n".join(buf)))
            buf, buf_page = [], None

    for b in blocks:
        if b.kind == "heading":
            if b.level == 1:
                continue                      # document title / banner is not a section
            flush()
            section = b.text
        elif b.kind == "table":
            flush()
            chunks.append(RawChunk(section, b.page, "table", table_to_text(section, b.rows), b.rows))
        else:
            label = b.label or None
            if label and label != section and b.label != "Introduction":
                flush(); section = label      # .txt list items are their own citable sections
            elif label == "Introduction" and section not in ("Introduction", "Overview"):
                flush(); section = "Introduction"
            if buf and sum(len(x) for x in buf) + len(b.text) > max_chars:
                flush()
            if not buf:
                buf_page = b.page
            buf.append(b.text)
    flush()
    return chunks


def index_text(title: str, doc_date: str, section: str, text: str) -> str:
    """What the search indexes: the chunk text with its document context prepended, so that
    'Q2 revenue' can find a table whose own text never says 'Q2 review'."""
    return f"{title} ({doc_date}) - {section}\n{text}"
