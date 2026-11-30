"""Harness adapters: native hook payload -> AgentEvent.

To add a harness: write a module with SOURCE and normalize(), register it
below, and get that harness's events to the daemon's socket with that SOURCE:
point its hooks at `agentbar-hook <SOURCE>` (Claude Code), or forward them from a
harness plugin (OpenCode, see opencode_plugin.ts).
"""

from __future__ import annotations

from collections.abc import Callable

from ..model import AgentEvent
from . import claude_code, opencode

Normalizer = Callable[[dict, float, "int | None"], "AgentEvent | None"]

NORMALIZERS: dict[str, Normalizer] = {
    claude_code.SOURCE: claude_code.normalize,
    opencode.SOURCE: opencode.normalize,
}


def normalize(source: str, payload: dict, ts: float, pid: int | None) -> AgentEvent | None:
    fn = NORMALIZERS.get(source)
    return fn(payload, ts, pid) if fn else None
