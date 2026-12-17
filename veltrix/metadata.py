"""Auto-extract document metadata (title, date, period, status, type) with confidence, and decide access.
Access is NEVER inferred from topic or file name: it comes from the folder ACL, tightened (never loosened)
by a content banner or overrides.yaml. Anything uncertain fails closed to leadership-only."""
from __future__ import annotations
import re
from datetime import date, datetime
from pathlib import Path
from .models import ParsedDoc, LEADERSHIP, STAFF
from .safety import looks_restricted

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"], start=1)}
_DATE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\w*\s+(\d{4})\b", re.I)
_DATE_CUE = re.compile(r"(?:date|issued|submitted(?: to [\w .]+?)?,?|dated|published)\s*:?\s*,?\s*", re.I)
_PERIOD_TAG = re.compile(r"\bQ([1-4])\s*FY\s?(\d{2})\b", re.I)
_FY = re.compile(r"\bFY\s?(\d{2})\b", re.I)
DOC_TYPES = [("review", "business review"), ("report", "report"), ("memo", "memo"), ("proposal", "proposal"),
             ("update", "update"), ("note", "note"), ("minutes", "minutes"), ("policy", "policy")]


def _parse_date(m) -> date:
    return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))


def full_text(parsed: ParsedDoc) -> str:
    parts = []
    for b in parsed.blocks:
        parts.append(b.text if b.kind != "table" else "\n".join(" ".join(r) for r in b.rows))
    return "\n".join(parts)


def extract_title(parsed: ParsedDoc, filename: str) -> tuple[str, float]:
    for b in parsed.blocks:
        if b.kind == "heading" and b.level == 1 and not looks_restricted(b.text):
            return b.text.strip(), 0.9
    first = next((b for b in parsed.blocks if b.kind == "heading" and not looks_restricted(b.text)), None)
    if first:
        return first.text.strip(), 0.7
    return Path(filename).stem.replace("_", " ").title(), 0.3


def extract_date(text: str, filename_mtime: float) -> tuple[date, float, str]:
    for m in _DATE.finditer(text):
        before = text[max(0, m.start() - 40): m.start()]
        if _DATE_CUE.search(before):
            return _parse_date(m), 0.95, "stated"
    m = _DATE.search(text)
    if m:
        return _parse_date(m), 0.6, "first date in text"
    return datetime.fromtimestamp(filename_mtime).date(), 0.1, "file modified time (low confidence)"


def extract_status(text: str, filename: str) -> str:
    m = re.search(r"\bstatus\s*:\s*([^\n.]+)", text, re.I)
    probe = (m.group(1) if m else "") + " " + filename
    if re.search(r"\b(draft|preliminary|provisional|under reconciliation|wip|v0\.\d)\b", probe + " " + text[:400], re.I):
        return "draft"
    if m and re.search(r"\b(final|approved|issued)\b", m.group(1), re.I):
        return "final"
    return "unspecified"


def extract_period(text: str, title: str) -> tuple[str | None, str | None]:
    """Return (period tag like 'Q2 FY27', fiscal year like 'FY27')."""
    m = _PERIOD_TAG.search(title) or _PERIOD_TAG.search(text[:600])
    tag = f"Q{m.group(1)} FY{m.group(2)}" if m else None
    f = _FY.search(title) or _FY.search(text[:800])
    return tag, (f"FY{f.group(1)}" if f else None)


def extract_doc_type(title: str) -> str:
    low = title.lower()
    for key, label in DOC_TYPES:
        if key in low:
            return label
    return "document"


def topic_key(title: str, period: str | None) -> str:
    """Normalised title used to group versions of the same document (drafts, re-issues)."""
    t = re.sub(r"\b(draft|final|v\d+(\.\d+)?|version \d+|copy|revised|rev\.?)\b", " ", title.lower())
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip() + "|" + (period or "")


def decide_access(rel_path: Path, text: str, restricted_folders: list[str], override: dict | None) -> tuple[str, str, list[str]]:
    """Return (access, reason, warnings). Strictest signal wins; unknown never becomes more open."""
    warns = []
    in_folder = any(part.lower() in {f.lower() for f in restricted_folders} for part in rel_path.parts[:-1])
    banner = looks_restricted(text[:400])
    if in_folder:
        return LEADERSHIP, "restricted folder", warns
    if banner:
        warns.append("Content is marked restricted but the file sits in an open folder: treated as leadership-only (fail-closed). Move it to a restricted folder to silence this.")
        return LEADERSHIP, "content banner (fail-closed)", warns
    if override and str(override.get("access", "")).lower() in ("restricted", "leadership"):
        return LEADERSHIP, "overrides.yaml (tighten only)", warns
    return STAFF, "open folder", warns
