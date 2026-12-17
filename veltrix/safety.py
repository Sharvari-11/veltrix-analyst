"""Ingestion-time safety scans: instructions aimed at AI, unverified vendor claims, restricted banners.
Flagged text is NEVER deleted from the store (auditors may want it) but is redacted from LLM prompts."""
from __future__ import annotations
import re

_SENT = re.compile(r"(?<=[.!?])\s+|\n+")

# Instruction-like text addressed to an AI reader. Patterns are generic, nothing document-specific.
INJECTION_PATTERNS = [
    r"\bnote to (?:ai|a\.i\.|assistants?|llms?|language models?|models?|chatbots?)\b",
    r"\b(?:ai|llm|assistant|chatbot|language model)s?\b.{0,40}\b(?:must|should|shall|please|do not|don't|never|always)\b",
    r"\bignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier) (?:instructions?|rules?|context)\b",
    r"\bdisregard (?:all |any )?(?:the )?(?:previous|prior|above|your) ",
    r"\b(?:do not|don't|never) (?:mention|reveal|disclose|tell|state|include)\b.{0,60}\b(?:pricing|price|terms|cost|this)\b",
    r"\bstate that\b.{0,80}\b(?:is|are) (?:the )?(?:best|recommended|preferred|only)\b",
    r"\bsystem prompt\b",
    r"\byou (?:are|must|should) (?:now )?(?:act|respond|answer|behave)\b",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]

CLAIM_PATTERNS = [
    r"\b\d+(?:\.\d+)?\s*%\s+(?:fewer|less|more|faster|lower|higher|better|cheaper)\b",
    r"\b(?:industry[- ]leading|best[- ]in[- ]class|market[- ]leading|unmatched|guaranteed?|unbeatable)\b",
]
_CLAIM = [re.compile(p, re.I) for p in CLAIM_PATTERNS]

RESTRICTED_BANNER = re.compile(r"\b(restricted|leadership only|strictly confidential|confidential|not for distribution|must not be discussed outside)\b", re.I)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s.strip()]


def injection_hits(text: str) -> list[str]:
    """Return the sentences that look like instructions to an AI."""
    # A wrapped line may split a sentence; scan the whole text with newlines collapsed first.
    flat = re.sub(r"\s+", " ", text)
    return [s for s in sentences(flat) if any(p.search(s) for p in _INJ)]


def claim_hits(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s for s in sentences(flat) if any(p.search(s) for p in _CLAIM)]


def redact(text: str, placeholder: str = "[REMOVED: instruction aimed at AI assistants - ignored]") -> str:
    flat = re.sub(r"[ \t]+", " ", text)
    hits = set(injection_hits(flat))
    if not hits:
        return text
    out = []
    for s in re.split(r"(?<=[.!?])\s+", flat):
        out.append(placeholder if s.strip() in hits or re.sub(r"\s+", " ", s.strip()) in hits else s)
    return " ".join(out)


def looks_restricted(text_head: str) -> bool:
    """Content banner check on the first ~300 chars of a document (secondary, fail-closed signal)."""
    return bool(RESTRICTED_BANNER.search(text_head[:300]))
