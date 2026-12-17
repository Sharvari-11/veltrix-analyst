"""Deterministic answer checks. These run on EVERY answer, in production, with no human in the loop."""
from __future__ import annotations
import re

_CITE = re.compile(r"\[\s*((?:C?\d+)(?:\s*[,;]\s*C?\d+)*)\s*\]", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATE = re.compile(rf"\b\d{{1,2}}\s+{_MONTH}\s+\d{{4}}\b|\b{_MONTH}\s+\d{{4}}\b|\b\d{{1,2}}\s+{_MONTH}\b", re.I)
_TAGS = re.compile(r"\bQ[1-4]\b|\bFY\s?\d{2}\b|\bv\d+(?:\.\d+)?\b", re.I)
_NUM = re.compile(r"(?<![\w.])[-+\u2212]?\d[\d,]*(?:\.\d+)?%?")


def cited_ids(text: str) -> list[str]:
    ids = []
    for m in _CITE.finditer(text):
        ids += [x.strip().upper() for x in re.split(r"[,;]", m.group(1))]
    return ids


def _clean(text: str) -> str:
    t = _CITE.sub(" ", text)
    t = _DATE.sub(" ", t)
    return _TAGS.sub(" ", t)


def numbers(text: str, strict: bool) -> set[float]:
    """strict=True: only 'quantity-looking' numbers (answer side). strict=False: every number (evidence side)."""
    out = set()
    for tok in _NUM.findall(_clean(text)):
        raw = tok.replace("\u2212", "-").replace(",", "").rstrip("%").lstrip("+")
        try:
            v = float(raw)
        except ValueError:
            continue
        if strict:
            plain_year = re.fullmatch(r"(19|20)\d{2}", raw) is not None
            small_int = re.fullmatch(r"\d", raw) is not None and not tok.endswith("%")
            if plain_year or small_int:
                continue
        out.add(abs(v))
    return out


def ungrounded_numbers(answer: str, evidence: str, question: str = "") -> list[str]:
    ev = numbers(evidence + " " + question, strict=False)
    bad = []
    for tok in _NUM.findall(_clean(answer)):
        raw = tok.replace("\u2212", "-").replace(",", "").rstrip("%").lstrip("+")
        try:
            v = abs(float(raw))
        except ValueError:
            continue
        if v in numbers(tok, strict=True) and not any(abs(v - e) < 1e-9 for e in ev):
            bad.append(tok)
    return list(dict.fromkeys(bad))


def check_answer(answer: str, valid_ids: set[str], evidence: str, question: str) -> dict:
    ids = cited_ids(answer)
    invalid = sorted({i for i in ids if i not in valid_ids})
    has_numbers = bool(numbers(answer, strict=True))
    return {"cited": list(dict.fromkeys(ids)), "invalid_citations": invalid,
            "ungrounded_numbers": ungrounded_numbers(answer, evidence, question),
            "no_citation": (not ids) and len(answer.strip()) > 0}
