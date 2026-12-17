"""Plain dataclasses shared across modules."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional

LEADERSHIP = "leadership"
STAFF = "staff"


def can_read(role: str, access: str) -> bool:
    """Single source of truth for access decisions. Leadership reads everything; staff only 'staff' docs."""
    return role == LEADERSHIP or access == STAFF


@dataclass
class Block:
    """A parsed piece of a document, in reading order."""
    kind: str                      # 'heading' | 'para' | 'table'
    text: str = ""
    level: int = 2                 # heading level (1 = document title)
    page: Optional[int] = None
    rows: list = field(default_factory=list)   # for tables: list[list[str]]
    label: Optional[str] = None    # optional section label override (used by .txt list items)


@dataclass
class ParsedDoc:
    blocks: list[Block]
    props: dict = field(default_factory=dict)


@dataclass
class ChunkRec:
    chunk_id: int
    doc_id: str
    section: str
    page: Optional[int]
    kind: str                      # 'text' | 'table'
    text: str
    index_text: str
    flags: list = field(default_factory=list)
