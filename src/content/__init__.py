"""Markdown-backed content: the resources section.

`DOCS_ROOT` is the single anchor for the on-disk `docs/` tree, resolved relative
to the repo root (three levels up from this file: content/ -> src/ -> repo).
"""
from pathlib import Path

DOCS_ROOT = Path(__file__).resolve().parent.parent.parent / 'docs'
