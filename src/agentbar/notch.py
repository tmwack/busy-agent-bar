"""The notch head, minus AppKit: Frame -> an immutable Snapshot of what the notch's
ears and its dropdown show, and the geometry of the black shape. notch_app.py draws
it; keeping this pure keeps it testable on any platform, as layout.py is for the bar.

The right ear shows one glyph and label per session. Each state has its own glyph shape
as well as colour, so states are told apart without colour. Needs input also blinks,
and a working session's half-filled glyph turns (◐ ◓ ◑ ◒), as the bar's working tiles
move. The label is the project's emoji, if one is set, else the bar's initials. The
left ear shows the plugin's notch text when it has one (only the tokens built-in does:
today's count, such as 5.8M). Clicking an ear opens a dropdown that lists every session
with its state, age and folder, its subagents, the plugin area as text, today's tokens
(by kind, in a submenu) and the bar's status.

The shape covers the whole notch, a little wider and as deep as the menubar, with the
ears on its sides, rather than starting at the notch's edge. The notch's real height is
a fraction of a point off any round number in scaled display modes (1 pt is about 1.74
physical pixels at the 13" Air's default "looks like 1470x956"), so an ear that
merely meets the notch shows a step where the notch's rounded corner peeks out. Drawn
over the whole notch, every visible edge is ours.

The left ear stays short (the token count is at most four characters) because it
covers the end of the frontmost app's menus. Screens without a notch show nothing.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from .config import Config, NotchConfig
from .heads import Frame
from .layout import initials, name_emoji, project_value
from .model import AgentState, Session
from .usage import UsageSummary, compact

GLYPHS = {
    AgentState.NEEDS_INPUT: "◆",
    AgentState.WORKING: "◐",
    AgentState.DONE: "●",
    AgentState.IDLE: "○",
}
# A working glyph's quarter turns, clockwise from GLYPHS[WORKING]. All four are as wide
# as the other glyphs in the menu bar font (12 pt), so the labels beside them stay put.
SPIN = ("◐", "◓", "◑", "◒")
STATE_WORDS = {
    AgentState.NEEDS_INPUT: "needs input",
    AgentState.WORKING: "working",
    AgentState.DONE: "done",
    AgentState.IDLE: "idle",
}
SOURCES = {"claude-code": "Claude Code", "opencode": "OpenCode"}
PLUGIN_PREFIXES = {"built-in tokens": "Tokens today: "}
TOKENS_PLUGIN = "built-in tokens"
# The submenu's rows, biggest first in a typical day.
KIND_LABELS = (
    ("cache_read", "Cache reads"),
    ("cache_write", "Cache writes"),
    ("output", "Output"),
    ("input", "Fresh input"),
    ("other", "Not broken down"),
)
CLEAR_ACTION = "clearInactive:"  # the dropdown's "Clear N inactive sessions" item
CACHE_NOTE = "Cache reads are the conversation so far, re-read on every turn"
# Shown when some tokens came without a breakdown: from an OpenCode plugin installed
# before it, until `agentbar install` refreshes the plugin (that day's earlier tokens stay).
OTHER_NOTE = "Run agentbar install to break down OpenCode's tokens"


@dataclass(frozen=True)
class TitleItem:
    state: AgentState  # the session's top state, as the bar's label
    label: str
    dim: bool = False  # the blink's off phase
    turn: int = 0  # quarter turns of a working glyph

    @property
    def glyph(self) -> str:
        if self.state is AgentState.WORKING:
            return SPIN[self.turn % len(SPIN)]
        return GLYPHS[self.state]


@dataclass(frozen=True)
class Title:
    items: tuple[TitleItem, ...] = ()
    overflow: int = 0  # sessions left out of the title ("+N")


@dataclass(frozen=True)
class AgentRow:
    name: str
    state: AgentState


@dataclass(frozen=True)
class SessionRow:
    label: str
    top_state: AgentState
    state: AgentState  # the session's own state; top_state also counts its agents
    since: float  # when the session entered its state
    where: str
    source: str
    agents: tuple[AgentRow, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    title: Title
    sessions: tuple[SessionRow, ...] = ()
    plugin: str | None = None
    plugin_error: str | None = None
    bar: str | None = None
    demo: bool = False
    plugin_notch: str | None = None  # the plugin's short text for the notch's left ear
    usage: UsageSummary | None = None  # today's tokens by kind; None until counted
    warnings: tuple[str, ...] = ()  # things to fix, shown first in the dropdown's footer
    clearable: int = 0  # inactive sessions the "Clear" item would remove


@dataclass(frozen=True)
class Run:
    """A piece of the title text: a coloured glyph, a label, or the "+N" overflow."""

    text: str
    role: str  # "glyph", "label" or "more"
    state: AgentState | None = None
    dim: bool = False


@dataclass(frozen=True)
class MenuLine:
    text: str
    state: AgentState | None = None  # draws the state's glyph, coloured, before the text
    indent: int = 0
    submenu: tuple[MenuLine | None, ...] = ()  # opens to the side; None is a separator
    action: str | None = None  # clickable: the AppKit selector notch_app's menu target answers


def labels(sessions: list[Session], n: int, emojis: dict[str, str] | None = None) -> list[str]:
    """Each session's label: an emoji its name starts with ("📰 e-ink dashboard"), else
    its project's emoji, else the bar's initials without the "-" padding. Duplicates get
    a digit: bab1, bab2 (and two sessions in one project, 🦀1, 🦀2)."""
    bases = []
    for s in sessions:
        own, title = name_emoji(s.title)
        emoji = own or project_value(s, emojis or {})
        if emoji is not None:
            bases.append(emoji)
            continue
        name = title or os.path.basename((s.cwd or "").rstrip("/")) or s.session_id
        bases.append(initials(name, n).rstrip("-") or "?")
    counts = Counter(bases)
    seen: Counter[str] = Counter()
    out = []
    for base in bases:
        if counts[base] > 1:
            seen[base] += 1
            out.append(f"{base}{seen[base]}")
        else:
            out.append(base)
    return out


def listed(sessions: list[Session]) -> list[Session]:
    """Sessions the menu knows about: those with activity, in first-seen order."""
    return sorted((s for s in sessions if s.active), key=lambda s: s.first_seen)


def shown(sessions: list[Session], cfg: NotchConfig) -> tuple[list[Session], int]:
    """Sessions in the status item (the most active win, in first-seen order), and how many are left out."""
    pool = [s for s in listed(sessions) if cfg.show_idle or s.top_state is not AgentState.IDLE]
    if len(pool) <= cfg.max_sessions:
        return pool, 0
    chosen = sorted(pool, key=lambda s: (-s.top_state, s.first_seen))[: cfg.max_sessions]
    return sorted(chosen, key=lambda s: s.first_seen), len(pool) - cfg.max_sessions


def title_runs(
    items: tuple[TitleItem, ...] | list[TitleItem], overflow: int, labels: bool = True, emoji_only: bool = False
) -> tuple[Run, ...]:
    """The title as runs: "◆ bab  ◐ ire  +2" with labels, "◆ ◐ +2" without, and with
    emoji_only just the emoji labels ("◆  ◐ 🦀"; initials are always ASCII, emoji never)."""
    sep = "  " if labels else " "
    runs: list[Run] = []
    for i, item in enumerate(items):
        runs.append(Run((sep if i else "") + item.glyph, "glyph", item.state, item.dim))
        if labels and not (emoji_only and item.label.isascii()):
            runs.append(Run(" " + item.label, "label"))
    if overflow:
        runs.append(Run((sep if items else "") + f"+{overflow}", "more"))
    return tuple(runs)


def spinning(sessions: list[Session], cfg: NotchConfig) -> bool:
    return cfg.spin and any(s.top_state is AgentState.WORKING for s in shown(sessions, cfg)[0])


def blinking(sessions: list[Session], cfg: NotchConfig) -> bool:
    return cfg.blink and any(s.top_state is AgentState.NEEDS_INPUT for s in shown(sessions, cfg)[0])


def tilde(path: str, home: str | None = None) -> str:
    home = (home or os.path.expanduser("~")).rstrip("/")
    return "~" + path[len(home) :] if home and (path == home or path.startswith(home + "/")) else path


def where(s: Session, home: str | None = None) -> str:
    folder = tilde(s.cwd, home) if s.cwd else s.session_id[:12]
    return f"{s.title} — {folder}" if s.title else folder


def plugin_line(elements: dict[str, dict], status: dict | None) -> tuple[str | None, str | None]:
    """The plugin area as one line of text, and the plugin's error if it failed."""
    if not status:
        return None, None
    if status.get("error"):
        return None, str(status["error"])
    texts = [
        e["text"]
        for e in sorted(elements.values(), key=lambda e: (e.get("y", 0), e.get("x", 0)))
        if e.get("type") == "text" and str(e.get("text", "")).strip()
    ]
    if not texts:
        return None, None
    return PLUGIN_PREFIXES.get(status.get("command", ""), "") + " ".join(texts), None


def bar_line(bar: dict | None) -> str | None:
    if bar is None:
        return None
    if not bar.get("reachable", True):
        return "BUSY Bar: unreachable"
    return "BUSY Bar: yielding to the BUSY timer" if bar.get("blocked") else "BUSY Bar: ok"


def snapshot(frame: Frame, cfg: NotchConfig, home: str | None = None) -> Snapshot:
    every = listed(frame.sessions)
    names = dict(zip((s.session_id for s in every), labels(every, cfg.name_chars, cfg.emojis), strict=True))
    title_sessions, overflow = shown(frame.sessions, cfg)
    turn = int(frame.mono / cfg.spin_step_s) if cfg.spin else 0  # on the daemon's one frame clock
    items = tuple(
        TitleItem(
            s.top_state,
            names[s.session_id],
            dim=cfg.blink and s.top_state is AgentState.NEEDS_INPUT and not frame.blink_on,
            turn=turn if s.top_state is AgentState.WORKING else 0,  # only a turning glyph changes the snapshot
        )
        for s in title_sessions
    )
    rows = tuple(
        SessionRow(
            label=names[s.session_id],
            top_state=s.top_state,
            state=s.state,
            since=s.state_since,
            where=where(s, home),
            source=SOURCES.get(s.source, s.source),
            agents=tuple(
                AgentRow(a.agent_type or "agent", a.state)
                for a in sorted(s.agents.values(), key=lambda a: a.first_seen)
                if a.ended_at is None
            ),
        )
        for s in every
    )
    plugin, plugin_error = plugin_line(frame.plugin_elements, frame.plugin_status)
    if frame.usage is not None and (frame.plugin_status or {}).get("command") == TOKENS_PLUGIN:
        plugin = None  # the usage line says the same, with the breakdown
    return Snapshot(
        Title(items, overflow),
        rows,
        plugin,
        plugin_error,
        bar_line(frame.bar),
        frame.demo,
        frame.plugin_notch,
        frame.usage,
        frame.warnings,
        frame.clearable,
    )


def share(n: int, total: int) -> str:
    """n as a share of total: 98%, 1.4%, <0.1%, 0%."""
    if not n or not total:
        return "0%"
    pct = 100 * n / total
    if pct < 0.1:
        return "<0.1%"
    return f"{pct:.1f}%" if pct < 10 else f"{pct:.0f}%"


def usage_line(usage: UsageSummary) -> MenuLine:
    """Today's tokens, with a submenu that breaks them down by kind and by harness."""
    tokens = usage.all
    head = f"Tokens today: {compact(tokens.total)}"
    if not tokens.total:
        return MenuLine(head)
    kinds = [
        MenuLine(f"{label}: {compact(n)} ({share(n, tokens.total)})")
        for kind, label in KIND_LABELS
        if (n := getattr(tokens, kind)) or kind != "other"
    ]
    harnesses = [
        MenuLine(f"{name}: {compact(t.total)}")
        for name, t in (("Claude Code", usage.claude_code), ("OpenCode", usage.opencode))
        if t.total
    ]
    notes = [MenuLine(CACHE_NOTE)] + ([MenuLine(OTHER_NOTE)] if tokens.other else [])
    return MenuLine(head, submenu=(*kinds, None, *harnesses, None, *notes))


def age(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def menu_lines(snap: Snapshot, now: float) -> list[MenuLine | None]:
    """The dropdown, top to bottom; None is a separator. Ages are as of now, so the
    menu is built when it opens, not on every frame."""
    lines: list[MenuLine | None] = []
    if snap.demo:
        lines += [MenuLine("Demo playing; your sessions come back when it ends"), None]
    if not snap.sessions:
        lines.append(MenuLine("No sessions"))
    for s in snap.sessions:
        text = f"{s.label}   {STATE_WORDS[s.state]} {age(now - s.since)}   {s.where}   ({s.source})"
        lines.append(MenuLine(text, s.top_state))
        lines += [MenuLine(f"{a.name}   {STATE_WORDS[a.state]}", a.state, indent=1) for a in s.agents]
    footer = [MenuLine(f"⚠ {w[0].upper()}{w[1:]}") for w in snap.warnings]
    if snap.plugin_error:
        footer.append(MenuLine(f"⚠ Plugin failed: {snap.plugin_error}"))
    elif snap.plugin:
        footer.append(MenuLine(snap.plugin))
    if snap.usage is not None:
        footer.append(usage_line(snap.usage))
    if snap.bar:
        footer.append(MenuLine(snap.bar))
    if snap.clearable:
        n = snap.clearable
        footer.append(MenuLine(f"Clear {n} inactive session{'s' if n > 1 else ''}", action=CLEAR_ACTION))
    return [*lines, None, *footer] if footer else lines


OUTSET = 3.0  # without an ear, the shape's side sits this far outside the notch's, so the notch's edge stays hidden
PAD = 8.0  # between the notch and the text, and after the text
SHOULDER = 6.0  # the concave curves where the shape's sides meet the top of the screen
RADIUS = 10.0  # the shape's rounded bottom corners


def fit(title: Title, labels: bool, max_text_width: float, measure: Callable[[tuple[Run, ...]], float]):
    """Runs that fit max_text_width: every session with labels; else only the emoji
    labels (an emoji says more than initials, so it's the last label to go); else
    glyphs only; else the least active sessions move into the "+N" one at a time.
    Empty when there is nothing to show."""
    items, overflow = list(title.items), title.overflow
    if not items and not overflow:
        return ()
    if labels:
        runs = title_runs(items, overflow, labels=True)
        if measure(runs) <= max_text_width:
            return runs
        mixed = any(i.label.isascii() for i in items) and any(not i.label.isascii() for i in items)
        if mixed:
            runs = title_runs(items, overflow, labels=True, emoji_only=True)
            if measure(runs) <= max_text_width:
                return runs
    while True:
        runs = title_runs(items, overflow, labels=False)
        if not items or measure(runs) <= max_text_width:
            return runs
        # The least active goes first; among equals, the newest.
        drop = min(range(len(items)), key=lambda i: (items[i].state, -i))
        items.pop(drop)
        overflow += 1


def max_text_width(max_width: float) -> float:
    """Room for text in an ear max_width points wide (measured from the notch's edge)."""
    return max_width - 2 * PAD - SHOULDER


@dataclass(frozen=True)
class Notch:
    """The notch, in global screen coordinates (origin bottom left, as AppKit)."""

    left: float  # x of the notch's left edge
    right: float  # x of the notch's right edge
    top: float  # y of the screen's top edge
    height: float  # how deep to draw: the menubar's height, at least the notch's


def _extent(text_width: float | None) -> float:
    return PAD + text_width + PAD if text_width else OUTSET


def ear_frame(
    notch: Notch, text_width: float | None, left_width: float | None = None
) -> tuple[float, float, float, float]:
    """(x, y, width, height) of the window: the left ear for left_width points of text,
    the whole notch, then the right ear for text_width. A side without text ends just
    past the notch."""
    x = notch.left - _extent(left_width) - SHOULDER
    end = notch.right + _extent(text_width) + SHOULDER
    return (x, notch.top - notch.height, end - x, notch.height)


def text_x(notch: Notch, frame_x: float) -> float:
    """Where the right ear's text starts, in the window's own coordinates: PAD right of the notch."""
    return notch.right + PAD - frame_x


def left_text_x(notch: Notch, frame_x: float, left_width: float) -> float:
    """Where the left ear's text starts, in the window's own coordinates: it ends PAD left of the notch."""
    return notch.left - PAD - left_width - frame_x


def left_text(snap: Snapshot) -> str | None:
    """The left ear's text: the plugin's notch text (the tokens built-in's count), if any."""
    return snap.plugin_notch or None


class NotchHead:
    """Builds a Snapshot each frame and publishes it when it changes. publish is called on
    the daemon's thread; notch_app.py hands it to the main thread. ui_status, if given,
    adds the AppKit side's own status (also read from the daemon's thread)."""

    name = "notch"

    def __init__(
        self, cfg: Config, publish: Callable[[Snapshot], None], ui_status: Callable[[], dict] | None = None
    ) -> None:
        self.cfg = cfg.notch
        self.timing = cfg.timing
        self.publish = publish
        self.ui_status = ui_status
        self._last: Snapshot | None = None

    async def reset(self) -> None:
        self._last = None

    def invalidate(self) -> None:
        self._last = None

    async def show(self, frame: Frame) -> None:
        snap = snapshot(frame, self.cfg)
        if snap != self._last:
            self._last = snap
            self.publish(snap)

    def periods(self, sessions: list[Session]) -> list[float]:
        """Frames for the blink and the spin, only while something shown blinks or turns."""
        out = [self.timing.blink_period_s / 2] if blinking(sessions, self.cfg) else []
        return out + ([self.cfg.spin_step_s] if spinning(sessions, self.cfg) else [])

    def status(self) -> dict:
        shown = len(self._last.title.items) if self._last else 0
        return {"shown": shown, **(self.ui_status() if self.ui_status else {})}
