"""Session-level persistence — one folder per MRD.

Layout::

    data/sessions/<session_id>/
        meta.json     — title / stage / is_complete / created_at / updated_at
        mrd.md        — latest rendered Markdown
        mrd.json      — latest full structured state (Pydantic dump)
        mrd.html      — latest self-contained HTML

Why folder-per-session (instead of just a SQLite table):
- Lets users `cd data/sessions/<id>/` and read/diff files with normal tools.
- Lets us return a single zip for download with zero glue code.
- Plays nicely with future sync targets (S3, git repo, OneDrive…).

LangGraph's SQLite checkpointer remains the source of truth for
*conversation state* (so we can resume mid-dialog). This module is the
source of truth for *artifacts* (so users can find their MRDs).
"""

from __future__ import annotations

import io
import json
import os
import shutil
import zipfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

from src.state import MRDState

DEFAULT_SESSIONS_DIR = "./data/sessions"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionStore:
    """File-system backed store for per-session artifacts."""

    def __init__(self, root: str | Path = DEFAULT_SESSIONS_DIR):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------------
    # Path helpers
    # ---------------------------------------------------------------------
    def _dir(self, session_id: str) -> Path:
        # session_id is hex (uuid4().hex) — safe as a directory name.
        if not session_id or "/" in session_id or "\\" in session_id:
            raise ValueError(f"Invalid session_id: {session_id!r}")
        return self.root / session_id

    def _meta_path(self, session_id: str) -> Path:
        return self._dir(session_id) / "meta.json"

    # ---------------------------------------------------------------------
    # Title heuristic
    # ---------------------------------------------------------------------
    @staticmethod
    def derive_title(state: MRDState) -> str:
        """Pick the most informative non-empty field as the human title."""
        candidates = [
            state.objective.statement,
            state.background.structured,
        ]
        if state.key_actions:
            candidates.append(state.key_actions[0].description)
        for c in candidates:
            if c and c.strip():
                return c.strip()[:80]
        # Last resort: first user message
        for turn in state.chat_history:
            if turn.role == "user" and turn.content.strip():
                return turn.content.strip()[:80]
        return "未命名草稿"

    # ---------------------------------------------------------------------
    # Save / Load
    # ---------------------------------------------------------------------
    def save(self, state: MRDState) -> Path:
        """Write meta + 3 artifacts atomically-ish.

        Returns the session directory path.
        """
        # Local imports to avoid module-level cycles.
        from src.export import to_html, to_json, to_markdown

        sdir = self._dir(state.session_id)
        sdir.mkdir(parents=True, exist_ok=True)

        # --- artifacts ---
        _, md_text = to_markdown(state)
        _, json_text = to_json(state)
        _, html_text = to_html(state)
        (sdir / "mrd.md").write_text(md_text, encoding="utf-8")
        (sdir / "mrd.json").write_text(json_text, encoding="utf-8")
        (sdir / "mrd.html").write_text(html_text, encoding="utf-8")

        # --- meta ---
        existing = self._read_meta(state.session_id)
        created_at = (existing or {}).get("created_at") or _now_iso()
        meta = {
            "session_id": state.session_id,
            "title": self.derive_title(state),
            "stage": state.stage.value,
            "is_complete": bool(state.is_complete),
            "schema_version": state.schema_version,
            "created_at": created_at,
            "updated_at": _now_iso(),
            "missing_fields": list(state.missing_fields),
            "ka_count": len(state.key_actions),
            "turn_count": len(state.chat_history),
        }
        self._meta_path(state.session_id).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return sdir

    def _read_meta(self, session_id: str) -> Optional[dict]:
        p = self._meta_path(session_id)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def load_state(self, session_id: str) -> Optional[MRDState]:
        """Reconstruct an MRDState from the on-disk JSON dump.

        Useful when LangGraph's checkpoint isn't available (e.g. user
        copied a session folder from another machine).
        """
        p = self._dir(session_id) / "mrd.json"
        if not p.exists():
            return None
        raw = json.loads(p.read_text(encoding="utf-8"))
        # `_meta` is added at export time and isn't a model field.
        raw.pop("_meta", None)
        return MRDState.model_validate(raw)

    # ---------------------------------------------------------------------
    # List / Delete
    # ---------------------------------------------------------------------
    def list_sessions(self) -> list[dict]:
        """Return all session metadata, newest-updated first."""
        out: list[dict] = []
        for child in self.root.iterdir():
            if not child.is_dir():
                continue
            meta = self._read_meta(child.name)
            if meta:
                out.append(meta)
        out.sort(key=lambda m: m.get("updated_at", ""), reverse=True)
        return out

    def delete(self, session_id: str) -> bool:
        sdir = self._dir(session_id)
        if not sdir.exists():
            return False
        shutil.rmtree(sdir)
        return True

    # ---------------------------------------------------------------------
    # Zip
    # ---------------------------------------------------------------------
    def to_zip_bytes(self, session_id: str) -> bytes:
        """Pack the entire session folder into an in-memory zip."""
        sdir = self._dir(session_id)
        if not sdir.exists():
            raise FileNotFoundError(f"Session not found: {session_id}")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(sdir.iterdir()):
                if f.is_file():
                    zf.write(f, arcname=f"{session_id[:8]}/{f.name}")
        return buf.getvalue()


# =============================================================================
# Singleton accessor
# =============================================================================
@lru_cache(maxsize=1)
def get_session_store() -> SessionStore:
    root = os.getenv("SESSIONS_DIR", DEFAULT_SESSIONS_DIR)
    return SessionStore(root)
