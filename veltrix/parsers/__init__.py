"""Parser registry. Adding a new file format = write one function and register it here."""
from __future__ import annotations
from pathlib import Path
from ..models import ParsedDoc
from .pdf import parse_pdf
from .docx import parse_docx
from .text import parse_text

PARSERS = {".pdf": parse_pdf, ".docx": parse_docx, ".txt": parse_text, ".md": parse_text}
SUPPORTED = tuple(PARSERS)


def parse_file(path: Path) -> ParsedDoc:
    ext = path.suffix.lower()
    if ext not in PARSERS:
        raise ValueError(f"Unsupported file type: {ext}")
    return PARSERS[ext](path)
