"""Names you gave OpenCode sessions, remembered across daemon restarts.

Claude Code's hook sends a session's name with every prompt, so a restarted daemon
learns it again on the next one. OpenCode sends a rename once, when it happens, and
OpenCode doesn't record whether a session's title is its own auto-title or yours (see
adapters/opencode.py), so a restarted daemon couldn't tell from the title alone. The
daemon therefore keeps the names you set in the state dir and restores one the first
time it hears from that session again.

A name is forgotten when its session is deleted or archived, when you clear it, or
after MAX_AGE_S without a rename. Renames made while the daemon wasn't running are
missed: the remembered name stays until the next one.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

from .paths import state_dir

MAX_AGE_S = 30 * 86400


class RememberedNames:
    def __init__(self, path: Path | None = None, now: Callable[[], float] = time.time) -> None:
        self.path = path or state_dir() / "opencode-names.json"
        self._now = now
        self._names: dict[str, dict] = {}  # session id -> {"title": ..., "ts": ...}
        try:
            saved = json.loads(self.path.read_text())
            if isinstance(saved, dict):
                self._names = {
                    sid: entry
                    for sid, entry in saved.items()
                    if isinstance(entry, dict)
                    and isinstance(entry.get("title"), str)
                    and isinstance(entry.get("ts"), (int, float))
                }
        except (OSError, ValueError):
            pass
        self._prune()

    def get(self, session_id: str) -> str | None:
        entry = self._names.get(session_id)
        return entry["title"] if entry else None

    def set(self, session_id: str, title: str | None) -> None:
        """Remember a session's name; None (a cleared name) forgets it."""
        if title is None:
            self.forget(session_id)
            return
        if self.get(session_id) == title:
            return
        self._names[session_id] = {"title": title, "ts": self._now()}
        self._save()

    def forget(self, session_id: str) -> None:
        if self._names.pop(session_id, None) is not None:
            self._save()

    def _prune(self) -> None:
        cutoff = self._now() - MAX_AGE_S
        old = [sid for sid, entry in self._names.items() if entry["ts"] < cutoff]
        for sid in old:
            del self._names[sid]
        if old:
            self._save()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self._names, ensure_ascii=False, indent=1) + "\n")
            os.replace(tmp, self.path)
        except OSError:
            pass  # the names still work until the daemon restarts
