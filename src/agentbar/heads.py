"""Heads: where session state is shown. The daemon builds one Frame per tick and hands
it to every head: the BUSY Bar (BusyBarHead, here) and the MacBook notch (notch.py)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from . import layout
from .config import Config
from .model import Session
from .usage import UsageSummary


@dataclass(frozen=True)
class Frame:
    sessions: list[Session]
    now: float  # wall clock, unix seconds
    blink_on: bool  # the needs-input blink's phase
    shimmer_phase: int  # animation frame count
    plugin_elements: dict[str, dict] = field(default_factory=dict)  # the plugin area's latest drawing
    plugin_status: dict | None = None  # {"command", "last_run", "error"}, as in `agentbar status`
    bar: dict | None = None  # the BUSY Bar head's status; None without one
    demo: bool = False
    plugin_notch: str | None = None  # the plugin's short text for the notch's left ear, if it has one
    usage: UsageSummary | None = None  # today's tokens by kind, for the dropdown; None until counted
    mono: float = 0.0  # the monotonic frame clock, for a head's animations on periods of its own
    warnings: tuple[str, ...] = ()  # things to fix, such as a stale OpenCode plugin (install.stale_parts)
    clearable: int = 0  # shown sessions `agentbar clear` would remove (registry.inactive)


class Head(Protocol):
    name: str

    async def reset(self) -> None:
        """Clear what this head shows (startup / shutdown)."""

    def invalidate(self) -> None:
        """Forget what is shown; the next show redraws everything."""

    async def show(self, frame: Frame) -> None: ...

    def periods(self, sessions: list[Session]) -> list[float]:
        """Animation periods (seconds) this head needs frames on, for these sessions."""
        ...

    def status(self) -> dict: ...


class BusyBarHead:
    """Session tiles and the plugin area on the bar's front display, through a sink."""

    name = "busybar"

    def __init__(self, cfg: Config, sink) -> None:
        self.cfg = cfg
        self.sink = sink
        self.plugin_area = layout.region_x(cfg.layout) >= 1  # also fails fast on a layout that does not fit

    async def reset(self) -> None:
        await self.sink.reset()

    def invalidate(self) -> None:
        self.sink.invalidate()

    async def screen(self) -> bytes | None:
        return await self.sink.screen()

    async def show(self, frame: Frame) -> None:
        timing = self.cfg.timing
        desired = layout.render(
            frame.sessions, self.cfg.layout, frame.blink_on, frame.shimmer_phase, frame.now, timing.agent_pulse_s
        )
        if self.plugin_area:
            desired.update(frame.plugin_elements)  # the plugin keeps showing during a demo
        await self.sink.apply(desired)

    def periods(self, sessions: list[Session]) -> list[float]:
        timing, lay = self.cfg.timing, self.cfg.layout
        return [
            period
            for period, active in (
                (timing.blink_period_s / 2, layout.blinking(sessions, lay)),
                (timing.shimmer_step_s, layout.shimmering(sessions, lay)),
                (timing.agent_pulse_s / 2, layout.pulsing(sessions, lay)),
            )
            if active
        ]

    def status(self) -> dict:
        return {"blocked": self.sink.blocked, "reachable": self.sink.reachable}
