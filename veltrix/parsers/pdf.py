from __future__ import annotations
import re
from collections import Counter
from pathlib import Path
import pdfplumber
from ..models import Block, ParsedDoc

_PERIOD_TOKEN = re.compile(r"\bQ[1-4](?:\s*FY\s?\d{2})?\b", re.I)
_NUM_TAIL = re.compile(r"^(?P<label>.+?)\s+(?P<vals>(?:(?:Rs\.?\s*)?[-\u2212]?[\d,]+(?:\.\d+)?%?\s*)+)$")


def _in_any(top: float, bboxes) -> bool:
    return any(b[1] - 1 <= top <= b[3] + 1 for b in bboxes)


def _text_table_fallback(lines: list[dict]):
    """If the PDF has no ruled tables, detect 'header-with-periods + label/number rows' from text lines."""
    out, i = [], 0
    while i < len(lines):
        if _PERIOD_TOKEN.search(lines[i]["text"]) and i + 1 < len(lines) and _NUM_TAIL.match(lines[i + 1]["text"]):
            hdr = lines[i]["text"]
            first = _PERIOD_TOKEN.search(hdr)
            rows = [[hdr[: first.start()].strip() or "Item"] + [m.group(0) for m in _PERIOD_TOKEN.finditer(hdr)]]
            j = i + 1
            while j < len(lines) and (m := _NUM_TAIL.match(lines[j]["text"])):
                vals = re.findall(r"(?:Rs\.?\s*)?[-\u2212]?[\d,]+(?:\.\d+)?%?", m.group("vals"))
                rows.append([m.group("label")] + [v.strip() for v in vals])
                j += 1
            out.append((i, j, rows))
            i = j
        else:
            i += 1
    return out


def parse_pdf(path: Path) -> ParsedDoc:
    blocks: list[Block] = []
    with pdfplumber.open(str(path)) as pdf:
        meta = dict(pdf.metadata or {})
        for pno, page in enumerate(pdf.pages, start=1):
            tables = page.find_tables()
            bboxes = [t.bbox for t in tables]
            lines = [l for l in page.extract_text_lines(return_chars=True) if not _in_any(l["top"], bboxes)]
            # body font size = the size covering the most characters on the page (robust to ties)
            sizes = [round(c["size"], 1) for c in page.chars if c.get("text", "").strip()]
            body = Counter(sizes).most_common(1)[0][0] if sizes else 10.0
            items = []   # (top, Block, font size)
            for t in tables:
                rows = [[(c or "").strip() for c in r] for r in t.extract()]
                rows = [r for r in rows if any(r)]
                if rows:
                    items.append((t.bbox[1], Block("table", rows=rows, page=pno), body))
            # text-table fallback (only when pdfplumber found no ruled table on the page)
            skip = set()
            if not tables:
                for a, b, rows in _text_table_fallback(lines):
                    items.append((lines[a]["top"], Block("table", rows=rows, page=pno), body))
                    skip.update(range(a, b))
            para, last_top = [], None
            def flush():
                nonlocal para
                if para:
                    items.append((para[0][0], Block("para", " ".join(t for _, t in para), page=pno), body))
                    para = []
            for idx, l in enumerate(lines):
                if idx in skip:
                    flush(); continue
                text = l["text"].strip()
                if not text:
                    continue
                size = round(l["chars"][0]["size"], 1) if l["chars"] else body
                bold = "bold" in (l["chars"][0]["fontname"].lower() if l["chars"] else "")
                is_head = size >= body * 1.15 or (bold and size >= body and len(text) < 70 and not text.endswith("."))
                if is_head:
                    flush()
                    level = 1 if (pno == 1 and size >= body * 1.6) else 2
                    items.append((l["top"], Block("heading", text, level=level, page=pno), size))
                    last_top = None
                    continue
                # a new line continues the paragraph if it sits one normal line-height below the last one
                gap_ok = last_top is not None and (l["top"] - last_top) <= body * 1.6
                if para and not gap_ok:
                    flush()
                para.append((l["top"], text))
                last_top = l["top"]
            flush()
            items.sort(key=lambda x: x[0])
            if pno == 1 and items and items[0][1].kind == "heading":
                # the first heading(s) of the same size form the document title, even across line breaks
                first_size, title_parts = items[0][2], []
                while items and items[0][1].kind == "heading" and items[0][2] == first_size:
                    title_parts.append(items.pop(0)[1].text)
                items.insert(0, (0, Block("heading", " ".join(title_parts), level=1, page=1), first_size))
            blocks.extend(b for _, b, _ in items)
    return ParsedDoc(blocks, {"core_title": meta.get("Title"), "created": None, "modified": None})
