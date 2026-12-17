from __future__ import annotations
import re
from pathlib import Path
from ..models import Block, ParsedDoc

_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)")
_BULLET = re.compile(r"^\s*[-*\u2022]\s+(.*)")


def parse_text(path: Path) -> ParsedDoc:
    """Plain text: first non-empty line is the title; numbered / bulleted items become their own
    citable sections ('Item 2', 'Bullet 1'); everything else is grouped under 'Introduction'."""
    lines = [l.rstrip() for l in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    blocks: list[Block] = []
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines):
        blocks.append(Block("heading", lines[i].strip(), level=1))
        i += 1
    bullets = 0
    for line in lines[i:]:
        if not line.strip():
            continue
        m, b = _NUMBERED.match(line), _BULLET.match(line)
        if m:
            blocks.append(Block("para", m.group(2).strip(), label=f"Item {m.group(1)}"))
        elif b:
            bullets += 1
            blocks.append(Block("para", b.group(1).strip(), label=f"Bullet {bullets}"))
        else:
            blocks.append(Block("para", line.strip(), label="Introduction"))
    return ParsedDoc(blocks, {})
