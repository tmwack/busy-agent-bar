"""Today's token usage, for the built-in `tokens` plugin and the notch's dropdown.

Tokens are counted by kind: fresh input, output, prompt-cache writes and cache reads.
Cache reads are the earlier conversation re-read on each turn, so they are most of the
count in a long session. No prices: the figure is never a bill on a subscription, and a
price table would go stale.

Claude Code: read from its session transcripts. It writes one JSONL transcript per
session under ~/.claude/projects, with subagents' transcripts in nested subagents/
folders. Each assistant message records its token usage. One API response is split over
several entries that repeat the same usage, and resumed or forked sessions copy earlier
messages, so each message is counted once, by its message id.

OpenCode: counted as it happens. The agentbar OpenCode plugin sends each model step's
tokens (session.step.ended, compactions included) as a `usage` message, with the kinds
in `kinds`; the daemon adds them up per day and keeps them in the state dir, so they
survive a daemon restart. Steps that ran while the daemon was down aren't counted.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, fields
from datetime import date, datetime
from pathlib import Path

from .paths import state_dir

PROJECTS_DIR = Path.home() / ".claude" / "projects"
# Transcripts Claude Code writes for another harness that drives it. OpenCode runs
# Claude models through Claude Code's engine, which writes transcripts here marked
# entrypoint "opencode"; the agentbar OpenCode plugin already counts those steps, so
# counting the transcripts too doubled the total (195M became 392M on 2026-12-06).
COUNTED_ELSEWHERE = frozenset({"opencode"})
# Claude Code usage field -> kind. Thinking is already part of output_tokens.
CLAUDE_FIELDS = {
    "input_tokens": "input",
    "output_tokens": "output",
    "cache_creation_input_tokens": "cache_write",
    "cache_read_input_tokens": "cache_read",
}
# OpenCode plugin `kinds` key -> kind. OpenCode counts reasoning apart from output;
# Claude Code counts it as output, so it goes there.
OPENCODE_KINDS = {
    "input": "input",
    "output": "output",
    "reasoning": "output",
    "cache_read": "cache_read",
    "cache_write": "cache_write",
}


@dataclass(frozen=True)
class Tokens:
    """Token counts by kind. Frozen and comparable, so a snapshot that holds one only
    changes when a count does."""

    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0
    other: int = 0  # counted without a breakdown: an OpenCode plugin from before the kinds

    @property
    def total(self) -> int:
        return sum(getattr(self, f.name) for f in fields(self))

    def __add__(self, other: Tokens) -> Tokens:
        return Tokens(**{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)})


@dataclass(frozen=True)
class UsageSummary:
    """Today's tokens for each harness."""

    claude_code: Tokens = Tokens()
    opencode: Tokens = Tokens()

    @property
    def all(self) -> Tokens:
        return self.claude_code + self.opencode


def compact(n: int) -> str:
    """A count in at most 4 characters, to fit 16 px in the small font: 812, 8.1k, 812k, 5.8M, 12M."""
    for size, suffix in ((10**9, "B"), (10**6, "M"), (10**3, "k")):
        if n >= size:
            value = n / size  # truncated, not rounded: never overstates, and 9999 stays "9.9k"
            return f"{int(value * 10) / 10:.1f}{suffix}" if value < 10 else f"{int(value)}{suffix}"
    return str(n)


class TokenCounter:
    """Tokens used today across every transcript. Each update reads only what's new."""

    def __init__(self, root: Path | None = None, today: Callable[[], date] = date.today) -> None:
        self.root = root or PROJECTS_DIR
        self._today = today
        self._day: date | None = None
        self._read_to: dict[Path, tuple[int, int]] = {}  # path -> (inode, bytes consumed)
        self._seen: set[str] = set()  # message ids already counted today
        self._kinds = dict.fromkeys(CLAUDE_FIELDS.values(), 0)

    @property
    def total(self) -> int:
        return sum(self._kinds.values())

    @property
    def tokens(self) -> Tokens:
        return Tokens(**self._kinds)

    def update(self) -> int:
        day = self._today()
        if day != self._day:  # a new day: start over from today's transcripts
            self._day, self._read_to, self._seen = day, {}, set()
            self._kinds = dict.fromkeys(CLAUDE_FIELDS.values(), 0)
        midnight = datetime.combine(day, datetime.min.time()).timestamp()
        for path in self.root.rglob("*.jsonl"):
            try:
                st = path.stat()
            except OSError:
                continue
            if st.st_mtime < midnight:
                continue  # untouched since before today, so nothing from today in it
            inode, offset = self._read_to.get(path, (st.st_ino, 0))
            if inode != st.st_ino or st.st_size < offset:
                offset = 0  # replaced or truncated: read it again (counted ids stay counted)
            if st.st_size > offset:
                self._read_to[path] = (st.st_ino, self._read(path, offset, day))
        return self.total

    def _read(self, path: Path, offset: int, day: date) -> int:
        with path.open("rb") as fh:
            fh.seek(offset)
            data = fh.read()
        end = data.rfind(b"\n") + 1  # a partly written last line waits for the next update
        for line in data[:end].splitlines():
            self._count(line, day)
        return offset + end

    def _count(self, line: bytes, day: date) -> None:
        if b'"usage"' not in line:
            return  # most entries aren't messages; skip them before parsing
        try:
            entry = json.loads(line)
        except ValueError:
            return
        message = entry.get("message")
        if entry.get("type") != "assistant" or not isinstance(message, dict):
            return
        if entry.get("entrypoint") in COUNTED_ELSEWHERE:
            return
        usage, message_id = message.get("usage"), message.get("id")
        if not isinstance(usage, dict) or not message_id or message_id in self._seen:
            return
        try:
            when = datetime.fromisoformat(str(entry["timestamp"]).replace("Z", "+00:00")).astimezone()
        except (KeyError, ValueError):
            return
        if when.date() != day:
            return
        self._seen.add(message_id)
        for field, kind in CLAUDE_FIELDS.items():
            if isinstance(n := usage.get(field), int) and not isinstance(n, bool):
                self._kinds[kind] += n


def opencode_kinds(tokens: int, kinds: object) -> dict[str, int]:
    """A plugin usage message's tokens by kind. Older plugins send no `kinds`; what isn't
    broken down counts as other."""
    out = {f.name: 0 for f in fields(Tokens)}
    if isinstance(kinds, dict):
        for key, kind in OPENCODE_KINDS.items():
            n = kinds.get(key)
            if isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0:
                out[kind] += int(n)
    out["other"] = max(tokens - sum(out.values()), 0)
    return out


class OpenCodeTokens:
    """Today's OpenCode tokens by kind, added up from the plugin's usage messages and kept on disk."""

    def __init__(self, path: Path | None = None, today: Callable[[], date] = date.today) -> None:
        self.path = path or state_dir() / "opencode-tokens.json"
        self._today = today
        self._day: date | None = None
        self._kinds = self._empty()
        try:
            saved = json.loads(self.path.read_text())
            day = date.fromisoformat(saved["day"])
            kinds = saved.get("kinds")
            if isinstance(kinds, dict):
                loaded = {k: int(kinds.get(k, 0)) for k in self._kinds}
            else:  # saved before the breakdown: the whole total is "other"
                loaded = {**self._empty(), "other": int(saved["total"])}
            self._day, self._kinds = day, loaded
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    @staticmethod
    def _empty() -> dict[str, int]:
        return {f.name: 0 for f in fields(Tokens)}

    def add(self, tokens: int, ts: float, kinds: object = None) -> None:
        day = datetime.fromtimestamp(ts).date()
        if day != self._today():
            return  # a late message from another day
        if day != self._day:
            self._day, self._kinds = day, self._empty()
        for kind, n in opencode_kinds(tokens, kinds).items():
            self._kinds[kind] += n
        self._save()

    def today(self) -> int:
        return self.tokens().total

    def tokens(self) -> Tokens:
        return Tokens(**self._kinds) if self._day == self._today() else Tokens()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            total = sum(self._kinds.values())
            tmp.write_text(json.dumps({"day": self._day.isoformat(), "total": total, "kinds": self._kinds}) + "\n")
            os.replace(tmp, self.path)
        except OSError:
            pass  # the count still works in memory
