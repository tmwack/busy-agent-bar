"""OpenCode events -> AgentEvent.

The agentbar OpenCode plugin (src/agentbar/opencode_plugin.ts) forwards server events
with the session already resolved: `session_id` is the root session, `agent_id` the
child session directly under it when the event comes from a subagent (OpenCode runs
subagents as child sessions), and `origin_id` the session the event came from.

State mapping:
  session.created (root)                     -> IDLE (hidden until it does something)
  session.created (child)                    -> no change; it shows once it runs
  session.execution.started                  -> WORKING
  session.tool.called                        -> WORKING (detail: tool name)
  session.step.ended / step.failed           -> WORKING
  permission.replied, form.replied/cancelled -> WORKING
  permission.asked                           -> NEEDS_INPUT (detail: permission action)
  form.created (question tool, elicitation)  -> NEEDS_INPUT
  session.execution.succeeded / failed /
                    interrupted              -> DONE; for a subagent, its square ends
  session.execution.interrupted (superseded) -> no change: a new execution follows
  session.deleted / session.archived         -> session removed (subagent: square ends)
  session.title.generating (plugin's own)    -> OpenCode is auto-titling; its next rename is ignored
  session.renamed                            -> the title, unless it's that auto-title
  session.moved                              -> no change of state; carries the new folder
  anything else                              -> no change

Events from a grandchild session keep the mapping, applied to the subagent square they
roll up to, but only the subagent's own session ends its square.

Titles: OpenCode titles every session automatically, and those titles would make poor
labels, so a tile is labelled by its project folder until you rename the session
yourself. The plugin's `title` hook reports each auto-title as it starts
(session.title.generating); the registry ignores the rename that follows it and keeps any
other rename as the title, as Claude Code's /rename is. Subagents' titles are ignored:
their squares have no label.
"""

from __future__ import annotations

from ..model import AgentEvent, AgentState, EventKind

SOURCE = "opencode"

WORKING_EVENTS = frozenset(
    {
        "session.execution.started",
        "session.tool.called",
        "session.step.ended",
        "session.step.failed",
        "permission.replied",
        "form.replied",
        "form.cancelled",
    }
)
NEEDS_INPUT_EVENTS = frozenset({"permission.asked", "form.created"})
FINISHED_EVENTS = frozenset(
    {"session.execution.succeeded", "session.execution.failed", "session.execution.interrupted"}
)
REMOVED_EVENTS = frozenset({"session.deleted", "session.archived"})


def normalize(payload: dict, ts: float, pid: int | None) -> AgentEvent | None:
    session_id = payload.get("session_id")
    name = payload.get("event")
    if not session_id or not name:
        return None

    agent_id = payload.get("agent_id") or None
    origin_id = payload.get("origin_id") or agent_id or session_id
    common = dict(
        source=SOURCE,
        session_id=str(session_id),
        ts=ts,
        cwd=payload.get("cwd"),
        pid=None,  # sessions live in the shared OpenCode service, not one process each
        agent_id=agent_id,
        agent_type=payload.get("agent_type") or None,
    )
    # The event is the subagent's own (not a grandchild's): only these end its square.
    own = agent_id is None or origin_id == agent_id

    def state(s: AgentState, detail: str | None = None) -> AgentEvent:
        return AgentEvent(kind=EventKind.STATE, state=s, detail=detail, **common)

    touch = AgentEvent(kind=EventKind.TOUCH, **common)
    end = AgentEvent(kind=EventKind.END, **common)

    if name == "session.created":
        return touch if agent_id else state(AgentState.IDLE)
    if name in WORKING_EVENTS:
        return state(AgentState.WORKING, payload.get("tool"))
    if name in NEEDS_INPUT_EVENTS:
        return state(AgentState.NEEDS_INPUT, payload.get("action") or ("question" if name == "form.created" else None))
    if name in FINISHED_EVENTS:
        if name == "session.execution.interrupted" and payload.get("reason") == "superseded":
            return touch
        if agent_id:
            return end if own else touch
        return state(AgentState.DONE, payload.get("reason"))
    if name in REMOVED_EVENTS:
        return end if own else touch
    if name == "session.title.generating" and not agent_id:
        return AgentEvent(kind=EventKind.TOUCH, title_pending=True, **common)
    if name == "session.renamed" and not agent_id and isinstance(title := payload.get("title"), str):
        return AgentEvent(kind=EventKind.TOUCH, renamed=title, **common)
    return touch
