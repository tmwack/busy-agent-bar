"""AppKit side of the menubar and notch heads: the status item (MenubarApp), the
drawing helpers the notch shares, and `run`, which hosts them.

AppKit must own the main thread, so with an AppKit head on, `run` starts the daemon's
asyncio loop on a worker thread and runs NSApplication on the main one. Snapshots cross
over with AppHelper.callAfter. macOS only; imported only when such a head is on.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import threading
import time
from typing import Protocol

import objc
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSColor,
    NSEvent,
    NSEventTypeApplicationDefined,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
)
from Foundation import (
    NSActivityUserInitiatedAllowingIdleSystemSleep,
    NSAttributedString,
    NSMakePoint,
    NSMutableAttributedString,
    NSObject,
    NSProcessInfo,
    NSTimer,
)
from PyObjCTools import AppHelper

from .config import MenubarConfig
from .menubar import EMPTY_GLYPH, GLYPHS, MenuLine, Run, Snapshot, Title, menu_lines, title_runs
from .model import AgentState

log = logging.getLogger(__name__)

# System colours adapt to light and dark mode and to the menubar's tint.
SYSTEM_COLORS = {
    AgentState.NEEDS_INPUT: "systemOrangeColor",
    AgentState.WORKING: "systemGreenColor",
    AgentState.DONE: "systemGreenColor",
    AgentState.IDLE: "secondaryLabelColor",
}
SIGNAL_POLL_S = 0.25


# -- drawing helpers (main thread)


def state_color(state: AgentState, colors: dict[AgentState, str]):
    """The configured #RRGGBB for a state, else its system colour."""
    hex_color = colors.get(state)
    if hex_color is None:
        return getattr(NSColor, SYSTEM_COLORS[state])()
    r, g, b = (int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, 1.0)


def runs_string(runs: tuple[Run, ...], colors: dict[AgentState, str], dim_alpha: float, font=None):
    """Title runs as one attributed string: glyphs in their state's colour (dimmed in the
    blink's off phase), labels in the label colour, "+N" in the secondary one."""
    font = font or NSFont.menuBarFontOfSize_(0)
    out = NSMutableAttributedString.alloc().init()
    for run in runs:
        if run.role == "glyph" and run.state is not None:
            color = state_color(run.state, colors)
            if run.dim:
                color = color.colorWithAlphaComponent_(dim_alpha)
        elif run.role == "label":
            color = NSColor.labelColor()
        else:
            color = NSColor.secondaryLabelColor()
        attrs = {NSFontAttributeName: font, NSForegroundColorAttributeName: color}
        out.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(run.text, attrs))
    return out


def glyph_image(state: AgentState, colors: dict[AgentState, str]):
    """The state's glyph, coloured, as a menu item image (plain titles keep the system's
    text colours, highlight included)."""
    attrs = {NSFontAttributeName: NSFont.menuFontOfSize_(0), NSForegroundColorAttributeName: state_color(state, colors)}
    text = NSAttributedString.alloc().initWithString_attributes_(GLYPHS[state], attrs)

    def draw(_rect) -> bool:
        text.drawAtPoint_(NSMakePoint(0, 0))
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_(text.size(), False, draw)


def fill_menu(menu, snap: Snapshot, colors: dict[AgentState, str]) -> None:
    """The dropdown for snap, with ages as of now."""
    menu.removeAllItems()
    add_lines(menu, menu_lines(snap, time.time()), colors)


def add_lines(menu, lines: list[MenuLine | None] | tuple[MenuLine | None, ...], colors: dict[AgentState, str]) -> None:
    """Menu items for lines; a line with a submenu gets one, built the same way."""
    for line in lines:
        if line is None:
            menu.addItem_(NSMenuItem.separatorItem())
            continue
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(line.text, None, "")
        if line.state is not None:
            item.setImage_(glyph_image(line.state, colors))
        item.setIndentationLevel_(line.indent)
        item.setEnabled_(True)  # no action: shown as normal text, clicking does nothing
        if line.submenu:
            submenu = NSMenu.alloc().initWithTitle_(line.text)
            submenu.setAutoenablesItems_(False)
            add_lines(submenu, line.submenu, colors)
            item.setSubmenu_(submenu)
        menu.addItem_(item)


# -- the status item


class _MenuDelegate(NSObject):
    """Rebuilds a menu as it opens."""

    def initWithFill_(self, fill):
        self = objc.super(_MenuDelegate, self).init()
        if self is None:
            return None
        self.fill = fill
        return self

    def menuNeedsUpdate_(self, menu) -> None:
        self.fill(menu)


class MenubarApp:
    def __init__(self, cfg: MenubarConfig) -> None:
        self.cfg = cfg
        self._snapshot = Snapshot(Title())
        self._title: Title | None = None
        self._item = None
        self._menu = None
        self._delegate = None

    def publish(self, snap: Snapshot) -> None:
        """Any thread."""
        AppHelper.callAfter(self._apply, snap)

    def _title_string(self, title: Title):
        runs = title_runs(title.items, title.overflow) or (Run(EMPTY_GLYPH, "more"),)
        return runs_string(runs, self.cfg.colors, self.cfg.dim_alpha)

    def _apply(self, snap: Snapshot) -> None:
        try:
            self._snapshot = snap
            if snap.title != self._title and self._item is not None:
                self._title = snap.title
                self._item.button().setAttributedTitle_(self._title_string(snap.title))
        except Exception:
            log.exception("menubar update failed")

    def fill_menu(self, menu) -> None:
        try:
            fill_menu(menu, self._snapshot, self.cfg.colors)
        except Exception:
            log.exception("menubar menu failed")

    def install(self) -> None:
        self._delegate = _MenuDelegate.alloc().initWithFill_(self.fill_menu)
        self._item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self._item.button().setToolTip_("agentbar")
        self._menu = NSMenu.alloc().init()
        self._menu.setAutoenablesItems_(False)
        self._menu.setDelegate_(self._delegate)
        self._item.setMenu_(self._menu)
        self._apply(self._snapshot)


# -- the host


class AppKitUI(Protocol):
    def install(self) -> None: ...


class _Ticker(NSObject):
    def tick_(self, _timer) -> None:
        pass  # only here so the main thread runs Python, and with it the signal handlers


def _quit() -> None:
    app = NSApplication.sharedApplication()
    app.stop_(None)
    # stop_ takes effect after the next event, so post one.
    wake = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
        NSEventTypeApplicationDefined, NSMakePoint(0, 0), 0, 0.0, 0, None, 0, 0, 0
    )
    app.postEvent_atStart_(wake, True)


def run(daemon, uis: list[AppKitUI]) -> None:
    """Run the daemon on a worker thread and AppKit (with these UIs) here, until
    SIGINT/SIGTERM or the daemon stops."""
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon
    for ui in uis:
        ui.install()
    # As an app the process can be napped, which coalesces timers: the blink and the
    # bar's animation would drift.
    activity = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
        NSActivityUserInitiatedAllowingIdleSystemSleep, "agentbar animates session state"
    )
    loop = asyncio.new_event_loop()
    failure: list[BaseException] = []

    def serve() -> None:
        try:
            loop.run_until_complete(daemon.run(install_signals=False))
        except BaseException as exc:  # noqa: BLE001 - re-raised on the main thread below
            failure.append(exc)
        finally:
            loop.close()
            AppHelper.callAfter(_quit)

    def on_signal(_signum, _frame) -> None:
        with contextlib.suppress(RuntimeError):  # the loop already closed
            loop.call_soon_threadsafe(daemon.stop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, on_signal)
    # Python runs signal handlers on the main thread, between bytecodes; while AppKit
    # waits for events no Python runs, so a timer lets them in.
    ticker = _Ticker.alloc().init()
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(SIGNAL_POLL_S, ticker, "tick:", None, True)
    worker = threading.Thread(target=serve, name="agentbar-daemon", daemon=True)
    worker.start()
    app.run()
    worker.join(timeout=5)
    NSProcessInfo.processInfo().endActivity_(activity)
    if failure:
        raise failure[0]
