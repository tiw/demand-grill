"""Prompt loader.

v0.1 stores prompts as yaml in ./prompts/ — version controlled by git.
v1.0 will graduate to a Prompt Registry (LangSmith Hub or self-hosted).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

_jinja = Environment(
    undefined=StrictUndefined,  # fail loud if a template var is missing
    autoescape=False,
    keep_trailing_newline=True,
)


@lru_cache(maxsize=32)
def _load_yaml(name: str) -> dict[str, Any]:
    path = PROMPTS_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Prompt not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def render(name: str, **vars: Any) -> str:
    """Render a prompt's `system` template with the given variables.

    Uses StrictUndefined so a forgotten variable surfaces immediately.
    """
    spec = _load_yaml(name)
    template_src = spec.get("system", "")
    template = _jinja.from_string(template_src)
    return template.render(**vars)


def get_meta(name: str) -> dict[str, Any]:
    """Return prompt metadata (name, version, description)."""
    spec = _load_yaml(name)
    return {k: spec.get(k) for k in ("name", "version", "description")}
