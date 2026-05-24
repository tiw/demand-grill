"""MRD export — Markdown / JSON / self-contained HTML.

v0.1 keeps it dependency-light: only ``markdown`` is added (≈30 KB, pure
Python). PDF / DOCX would require heavyweight deps (weasyprint / docx /
reportlab) and are deferred to v1.0.

All three formats include the same business content; they only differ in
how it travels:

- **Markdown** — paste into Confluence / Notion / 语雀
- **JSON**     — feed downstream systems (issue tracker, cost-estimator…)
- **HTML**     — single file with embedded CSS, share via email / IM
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Tuple

from src.state import MRDState

# Zip / SessionStore are imported lazily inside ``to_zip`` to keep this
# module import-cheap and free of cross-package cycles.


# =============================================================================
# Filename helper
# =============================================================================
_SLUG_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")


def _slug(text: str, max_len: int = 24) -> str:
    """Filesystem-safe slug, keeps Chinese characters."""
    text = (text or "").strip()
    text = _SLUG_RE.sub("-", text).strip("-")
    return text[:max_len] or "untitled"


def suggest_filename(state: MRDState, ext: str) -> str:
    """Build a self-describing filename: MRD_<title>_<sessionprefix>_<ts>.<ext>"""
    title_source = state.objective.statement or state.background.structured or "草稿"
    slug = _slug(title_source)
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    sid = state.session_id[:6]
    return f"MRD_{slug}_{sid}_{ts}.{ext.lstrip('.')}"


# =============================================================================
# Markdown
# =============================================================================
def to_markdown(state: MRDState) -> Tuple[str, str]:
    """Return (filename, markdown_bytes_as_str).

    Uses the already-rendered ``mrd_markdown`` if present; otherwise renders
    afresh by calling the Drafter. This makes the export safe even if the
    caller hasn't run a graph step yet.
    """
    md = state.mrd_markdown
    if not md:
        # Lazy import — drafter pulls Jinja2 which we already depend on.
        from src.nodes.drafter import drafter_node

        md = drafter_node(state).get("mrd_markdown", "")

    # Prepend a YAML-ish front-matter block so downstream tools can read meta.
    front_matter = (
        "<!--\n"
        f"session_id: {state.session_id}\n"
        f"schema_version: {state.schema_version}\n"
        f"stage: {state.stage.value}\n"
        f"exported_at: {datetime.now(timezone.utc).isoformat()}\n"
        f"is_complete: {state.is_complete}\n"
        "-->\n\n"
    )
    return suggest_filename(state, "md"), front_matter + md


# =============================================================================
# JSON
# =============================================================================
def to_json(state: MRDState) -> Tuple[str, str]:
    """Return (filename, pretty_json_str).

    Uses Pydantic's ``model_dump_json`` so nested slot models serialize
    correctly. ``mode='json'`` ensures datetimes / enums come out as strings.
    """
    payload = state.model_dump(mode="json")
    payload["_meta"] = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "exporter": "demand-grill v0.1",
    }
    return suggest_filename(state, "json"), json.dumps(
        payload, ensure_ascii=False, indent=2
    )


# =============================================================================
# HTML
# =============================================================================
_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<meta name="generator" content="Demand Grill v0.1">
<style>
  :root {{ color-scheme: light dark; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
                 "Microsoft YaHei", sans-serif;
    max-width: 760px;
    margin: 2rem auto;
    padding: 0 1.25rem 4rem;
    line-height: 1.7;
    color: #1f2328;
  }}
  h1, h2, h3 {{ font-weight: 600; line-height: 1.3; }}
  h1 {{ font-size: 1.9rem; border-bottom: 2px solid #d0d7de; padding-bottom: .4rem; }}
  h2 {{ font-size: 1.4rem; margin-top: 2rem; border-bottom: 1px solid #d0d7de;
        padding-bottom: .3rem; }}
  h3 {{ font-size: 1.1rem; margin-top: 1.5rem; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; }}
  th, td {{ border: 1px solid #d0d7de; padding: .5rem .75rem; text-align: left; }}
  th {{ background: #f6f8fa; }}
  blockquote {{
    border-left: 4px solid #d0d7de;
    color: #59636e;
    margin: 1rem 0;
    padding: .25rem 1rem;
  }}
  code {{ background: #f6f8fa; padding: 1px 6px; border-radius: 4px;
          font-size: .9em; }}
  hr {{ border: 0; border-top: 1px solid #d0d7de; margin: 2rem 0; }}
  .footer {{
    margin-top: 3rem; font-size: .85rem; color: #6e7781;
    border-top: 1px dashed #d0d7de; padding-top: 1rem;
  }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #0d1117; color: #e6edf3; }}
    h1, h2 {{ border-bottom-color: #30363d; }}
    th {{ background: #161b22; }}
    th, td {{ border-color: #30363d; }}
    code {{ background: #161b22; }}
    blockquote {{ border-left-color: #30363d; color: #8d96a0; }}
    hr, .footer {{ border-color: #30363d; }}
  }}
</style>
</head>
<body>
{body}
<div class="footer">
  Session <code>{session_id}</code> · Stage <code>{stage}</code> ·
  Exported {exported_at}<br>
  本文档由 <strong>Demand Grill</strong> v0.1 自动生成草稿，最终内容请人工审核。
</div>
</body>
</html>
"""


def to_html(state: MRDState) -> Tuple[str, str]:
    """Return (filename, html_str).

    Uses python-markdown with the ``tables`` extension so the slot table
    in the Drafter template renders correctly.
    """
    import markdown as md_lib  # local import keeps top-level cheap

    _, md_text = to_markdown(state)
    body_html = md_lib.markdown(
        md_text,
        extensions=["tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )

    title = (
        f"MRD - {state.objective.statement}"
        if state.objective.statement
        else "MRD 草稿"
    )

    html = _HTML_TEMPLATE.format(
        title=_html_escape(title),
        body=body_html,
        session_id=state.session_id[:8],
        stage=state.stage.value,
        exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    return suggest_filename(state, "html"), html


def _html_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# =============================================================================
# Zip — pack the entire session folder
# =============================================================================
def to_zip(state: MRDState) -> Tuple[str, bytes]:
    """Return (filename, zip_bytes) for the whole on-disk session folder.

    Side effect: ensures the session is saved before zipping (so users always
    get the most recent artifacts even if they hit Export immediately after
    editing).
    """
    from src.persistence import get_session_store

    store = get_session_store()
    store.save(state)
    blob = store.to_zip_bytes(state.session_id)
    return suggest_filename(state, "zip"), blob
