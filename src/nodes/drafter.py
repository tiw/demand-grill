"""Drafter Node — renders State to Markdown via Jinja2.

Per ADR-002: v0.1 does NOT call an LLM here. Rendering is deterministic;
LLM-based stylistic polish can be added in v1.0 if real users need it.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.state import MRDState

TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates"

_jinja = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(disabled_extensions=("md", "j2")),
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


def drafter_node(state: MRDState) -> dict:
    template = _jinja.get_template("mrd.md.j2")
    markdown = template.render(state=state)
    return {"mrd_markdown": markdown}
