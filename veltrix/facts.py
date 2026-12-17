"""Generic fact extraction. No fixed schema: every table row/column and every 'X was N (parts)' sentence becomes
a long-format row (metric, dimension, entity, period, value, unit). Names are normalised through the editable
vocabulary; unknown names are kept as written and flagged. All later arithmetic is done in Python on these rows."""
from __future__ import annotations
import difflib
import re
from dataclasses import dataclass, field
from .config import Vocab
from .safety import sentences

TOTAL_WORDS = {"total", "overall", "grand total", "all regions", "all"}
_PERIOD_FULL = re.compile(r"^\s*Q([1-4])(?:\s*FY\s?(\d{2}))?\s*$", re.I)
_RESTATE_CUE = re.compile(r"\b(on the same basis|restated|re-stated|revised|adjusted|like-for-like|comparable basis)\b", re.I)
_BASIS_NOTE = re.compile(r"(\bfrom q[1-4]\b.*\b(deduct|exclud|includ|net of|gross of|now|restat)|\bon the same basis\b|\brestated\b)", re.I)
_CLAUSE = re.compile(
    r"(?P<period>Q[1-4](?:\s*FY\s?\d{2})?)\s+(?P<metric>[A-Za-z][A-Za-z ]*?)\s+(?:was|were|stood at|rose to|fell to)\s+"
    r"(?P<cur>Rs\.?\s*)?(?P<val>[\d,]+(?:\.\d+)?)\s*(?P<unit>crore|lakh|%|percent)?(?:\s*\((?P<parts>[^)]*)\))?", re.I)
_PART = re.compile(r"([A-Za-z][A-Za-z ]*?)\s+([\d,]+(?:\.\d+)?)")


@dataclass
class FactRow:
    metric: str
    metric_raw: str
    dimension: str | None
    entity: str
    entity_raw: str
    period: str | None
    value: float
    raw: str
    unit: str | None
    is_total: bool
    restated: bool
    kind: str                # 'table' | 'prose'
    section: str = ""
    page: int | None = None
    group: int = 0
    normalized: bool = True
    chunk_index: int = -1


def norm_period(s: str, default_fy: str | None) -> str | None:
    m = _PERIOD_FULL.match(s or "")
    if not m:
        return None
    fy = f"FY{m.group(2)}" if m.group(2) else default_fy
    return f"Q{m.group(1)} {fy}" if fy else f"Q{m.group(1)}"


def parse_number(cell: str):
    """'1,840' -> (1840.0,'1,840',None); '31.5%' -> (31.5,'31.5','%'); 'Rs 2,150' -> (2150.0,'2,150','Rs')."""
    c = (cell or "").strip().replace("\u2212", "-")
    m = re.fullmatch(r"(Rs\.?\s*)?(-?[\d,]+(?:\.\d+)?)\s*(%|crore|lakh)?(?:\s+[A-Za-z]+)?", c)
    if not m:
        return None
    raw = m.group(2)
    try:
        val = float(raw.replace(",", ""))
    except ValueError:
        return None
    unit = m.group(3) or ("Rs" if m.group(1) else None)
    return val, raw, unit


def normalize_metric(raw: str, vocab: Vocab) -> tuple[str, bool]:
    key = re.sub(r"[^a-z0-9 ]+", " ", raw.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    if key in vocab.metric_alias:
        return vocab.metric_alias[key], True
    close = difflib.get_close_matches(key, list(vocab.metric_alias), n=1, cutoff=0.85)
    if close:
        return vocab.metric_alias[close[0]], True
    return re.sub(r"\s+", "_", key), False


def normalize_entity(raw: str, vocab: Vocab) -> tuple[str, bool, bool]:
    """-> (canonical, is_total, is_region)"""
    key = raw.strip().lower()
    if key in TOTAL_WORDS:
        return "Total", True, False
    if key in vocab.region_alias:
        return vocab.region_alias[key], False, True
    return raw.strip()[:1].upper() + raw.strip()[1:], False, False


def _unit_from_caption(caption: str) -> str | None:
    m = re.search(r"\(([^)]+)\)", caption or "")
    return m.group(1).strip() if m else None


def _split_by(caption: str) -> tuple[str, str | None]:
    cap = re.sub(r"\([^)]*\)", "", caption or "").strip()
    cap = re.sub(r"^(appendix|table|annex)\s*[:\-]\s*", "", cap, flags=re.I)
    m = re.split(r"\s+by\s+", cap, maxsplit=1, flags=re.I)
    return (m[0].strip(), m[1].strip().lower()) if len(m) == 2 else (cap, None)


def facts_from_table(rows: list[list[str]], caption: str, vocab: Vocab, fy: str | None, group0: int = 0) -> list[FactRow]:
    if len(rows) < 2 or len(rows[0]) < 2:
        return []
    header, body = [h.strip() for h in rows[0]], rows[1:]
    out: list[FactRow] = []
    per_cols = [(j, norm_period(h, fy)) for j, h in enumerate(header) if j > 0 and norm_period(h, fy)]
    cap_unit = _unit_from_caption(caption)
    if per_cols:                                   # A) periods across the top
        base, dim = _split_by(caption)
        rows_are_metrics = header[0].lower() in vocab.metric_row_headers
        for ri, r in enumerate(body):
            label = r[0].strip()
            if not label:
                continue
            for j, period in per_cols:
                num = parse_number(r[j]) if j < len(r) else None
                if not num:
                    continue
                val, raw, cell_unit = num
                if rows_are_metrics:
                    mraw, ent, is_tot, dimension = label, "Total", True, None
                else:
                    mraw = base or caption or header[0]
                    ent, is_tot, is_reg = normalize_entity(label, vocab)
                    dimension = "region" if is_reg else (dim or header[0].lower())
                    if is_tot:
                        dimension = dim or header[0].lower()
                m, ok = normalize_metric(mraw, vocab)
                out.append(FactRow(m, mraw, dimension, ent, label, period, val, raw, cell_unit or cap_unit, is_tot,
                                   False, "table", group=group0, normalized=ok))
        return out
    first_col = [r[0] for r in body if r]
    if first_col and all(norm_period(c, fy) for c in first_col):   # B) periods down the side
        for j in range(1, len(header)):
            for r in body:
                num = parse_number(r[j]) if j < len(r) else None
                if not num:
                    continue
                val, raw, cell_unit = num
                m, ok = normalize_metric(header[j], vocab)
                out.append(FactRow(m, header[j], None, "Total", "Total", norm_period(r[0], fy), val, raw,
                                   cell_unit or cap_unit, True, False, "table", group=group0, normalized=ok))
    return out                                     # C) anything else (e.g. Term/Offer) stays text-only


def facts_from_prose(text: str, vocab: Vocab, fy: str | None, group0: int = 0) -> list[FactRow]:
    out: list[FactRow] = []
    flat = re.sub(r"\s+", " ", text)
    g = group0
    for sent in re.split(r"(?<=[.!?])\s+", flat):
        restated = bool(_RESTATE_CUE.search(sent))
        last_period = None
        for m in _CLAUSE.finditer(sent):
            p = m.group("period")
            if not re.search(r"FY", p, re.I) and fy:
                p = f"{p.upper()} {fy}"
            period = re.sub(r"\s+", " ", p.upper().replace("FY ", "FY"))
            mraw = m.group("metric").strip()
            met, ok = normalize_metric(mraw, vocab)
            val = float(m.group("val").replace(",", ""))
            unit = m.group("unit")
            unit = "%" if unit and unit.lower() in ("%", "percent") else (("Rs " + unit) if unit and m.group("cur") else unit)
            parts = m.group("parts")
            part_rows = []
            if parts:
                for pm in _PART.finditer(parts):
                    ent, tot, reg = normalize_entity(pm.group(1), vocab)
                    part_rows.append((ent, pm.group(1).strip(), float(pm.group(2).replace(",", "")), pm.group(2), reg))
            dim = "region" if part_rows and all(r[4] for r in part_rows) else None
            g += 1
            out.append(FactRow(met, mraw, dim, "Total", "Total", period, val, m.group("val"), unit, True, restated, "prose", group=g, normalized=ok))
            for ent, eraw, v, rawv, reg in part_rows:
                out.append(FactRow(met, mraw, dim or "region", ent, eraw, period, v, rawv, unit, False, restated, "prose", group=g, normalized=ok))
    return out


def basis_notes(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s for s in sentences(flat) if _BASIS_NOTE.search(s)]


def check_totals(facts: list[FactRow]) -> list[str]:
    """Reconciliation check: within one table/sentence, do the parts add up to the stated total?"""
    warns, by = [], {}
    for f in facts:
        by.setdefault((f.group, f.metric, f.period), []).append(f)
    for (_, metric, period), rows in by.items():
        tot = [r for r in rows if r.is_total]
        parts = [r for r in rows if not r.is_total]
        if len(tot) == 1 and len(parts) >= 2:
            s = sum(p.value for p in parts)
            if abs(s - tot[0].value) > max(0.051, 0.005 * abs(tot[0].value)):
                warns.append(f"Total does not reconcile for {metric} {period}: parts sum to {s:g} but total is {tot[0].value:g}.")
    return warns
