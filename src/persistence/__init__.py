"""Persistence layer.

v0.1:
- ``edit_diff`` — SQLite for AI/user diff pairs (the data flywheel seed).
- ``sessions``  — folder-per-MRD on the filesystem (artifacts + meta).

v0.5+: Episodic memory (user preferences) joins this layer.
"""

from src.persistence.edit_diff import (
    EditDiffStore,
    compute_diff,
    get_default_store,
)
from src.persistence.sessions import SessionStore, get_session_store

__all__ = [
    "EditDiffStore",
    "SessionStore",
    "compute_diff",
    "get_default_store",
    "get_session_store",
]
