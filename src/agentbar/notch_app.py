"""AppKit side of the notch head: a borderless, transparent panel above the menubar,
drawing a black shape over the whole notch with an ear on its right that holds the
session glyphs, and one on its left for the plugin's notch text (today's tokens) when
there is one. See notch.py for why it covers the notch rather than meeting it.

Clicks pass through everywhere except the ears themselves (the window is only as big
as the shape), and clicking an ear opens the dropdown. The panel joins every Space and
shows over fullscreen apps, where the strip beside the notch is black anyway. With no
notched screen it hides, and it follows display changes.

AppKit must own the main thread, so with the notch head on, `run` starts the daemon's
asyncio loop on a worker thread and runs NSApplication on the main one. Snapshots cross
over with AppHelper.callAfter. macOS only; imported only when the notch head is on.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import threading
import time

import objc
from AppKit import (
    NSAppearance,
    NSAppearanceNameDarkAqua,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSApplicationDidChangeScreenParametersNotification,
    NSBackingStoreBuffered,
    NSBezierPath,
    NSColor,
    NSEvent,
    NSEventTypeApplicationDefined,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSMainMenuWindowLevel,
    NSMenu,
    NSMenuItem,
    NSPanel,
    NSScreen,
    NSView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorIgnoresCycle,
    NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
)
from Foundation import (
    NSActivityUserInitiatedAllowingIdleSystemSleep,
    NSAttributedString,
    NSMakePoint,
    NSMakeRect,
    NSMutableAttributedString,
    NSNotificationCenter,
    NSObject,
    NSProcessInfo,
    NSTimer,
)
from PyObjCTools import AppHelper

from . import notch
from .config import NotchConfig
from .model import AgentState
from .notch import GLYPHS, MenuLine, Run, Snapshot, Title, menu_lines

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


def fill_menu(menu, snap: Snapshot, colors: dict[AgentState, str], target=None) -> None:
    """The dropdown for snap, with ages as of now. target answers the clickable lines'
    actions (MenuLine.action); without one they show as plain text."""
    menu.removeAllItems()
    add_lines(menu, menu_lines(snap, time.time()), colors, target)


def add_lines(
    menu, lines: list[MenuLine | None] | tuple[MenuLine | None, ...], colors: dict[AgentState, str], target=None
) -> None:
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
        if line.action and target is not None:
            item.setTarget_(target)
            item.setAction_(line.action)
        if line.submenu:
            submenu = NSMenu.alloc().initWithTitle_(line.text)
            submenu.setAutoenablesItems_(False)
            add_lines(submenu, line.submenu, colors)
            item.setSubmenu_(submenu)
        menu.addItem_(item)


# -- the notch


def notch_screen():
    """The screen with a notch (the built-in display), or None."""
    for screen in NSScreen.screens():
        if screen.safeAreaInsets().top > 0 and screen.auxiliaryTopRightArea().size.width > 0:
            return screen
    return None


def locate(screen) -> notch.Notch:
    frame = screen.frame()
    left_area, right_area = screen.auxiliaryTopLeftArea(), screen.auxiliaryTopRightArea()
    left = left_area.origin.x + left_area.size.width
    right = right_area.origin.x
    if not frame.origin.x <= right <= frame.origin.x + frame.size.width:
        left += frame.origin.x  # the areas came in screen-local coordinates
        right += frame.origin.x
    top = frame.origin.y + frame.size.height
    # The menubar (33 pt on a 13" Air: 32.5 pt of bar and a 1 px line) is deeper than
    # safeAreaInsets.top (32), and the notch's real bottom falls in between. With the
    # menubar hidden, visibleFrame reaches the top, so fall back to a point past the inset.
    visible = screen.visibleFrame()
    menubar = top - (visible.origin.y + visible.size.height)
    inset = screen.safeAreaInsets().top
    return notch.Notch(left=left, right=right, top=top, height=max(menubar, inset + 1))


class _EarView(NSView):
    def initWithApp_(self, app):
        self = objc.super(_EarView, self).initWithFrame_(NSMakeRect(0, 0, 1, 1))
        if self is None:
            return None
        self.app = app
        return self

    def acceptsFirstMouse_(self, _event) -> bool:
        return True  # one click opens the menu; the panel never becomes key

    def drawRect_(self, _rect) -> None:
        self.app.draw(self)

    def mouseDown_(self, _event) -> None:
        self.app.open_menu(self)


class _MenuTarget(NSObject):
    """Answers the dropdown's clickable items (MenuLine.action), on the main thread."""

    def initWithApp_(self, app):
        self = objc.super(_MenuTarget, self).init()
        if self is None:
            return None
        self.app = app
        return self

    def clearInactive_(self, _sender) -> None:
        self.app.clear_inactive()


class _ScreenObserver(NSObject):
    def initWithApp_(self, app):
        self = objc.super(_ScreenObserver, self).init()
        if self is None:
            return None
        self.app = app
        return self

    def screensChanged_(self, _note) -> None:
        self.app.screens_changed()


class NotchApp:
    def __init__(self, cfg: NotchConfig) -> None:
        self.cfg = cfg
        self.display: str | None = None  # read from the daemon's thread for `agentbar status`
        self._snapshot = Snapshot(Title())
        self._notch: notch.Notch | None = None
        self._text = None  # the right ear's
        self._left = None  # the left ear's
        self._panel = None
        self._view = None
        self._observer = None
        self._target = _MenuTarget.alloc().initWithApp_(self)  # kept here: a menu item's target is weak
        self.on_clear = None  # set by run(): clears inactive sessions on the daemon's loop

    def publish(self, snap: Snapshot) -> None:
        """Any thread."""
        AppHelper.callAfter(self._apply, snap)

    def status(self) -> dict:
        return {"display": self.display}

    # -- main thread

    def install(self) -> None:
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 1, 1),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered,
            False,
        )
        panel.setLevel_(NSMainMenuWindowLevel + 1)
        panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorStationary
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorIgnoresCycle
        )
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(False)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        # Light text on the black ear, whatever the system appearance.
        panel.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua))
        self._view = _EarView.alloc().initWithApp_(self)
        panel.setContentView_(self._view)
        self._panel = panel
        self._observer = _ScreenObserver.alloc().initWithApp_(self)
        NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self._observer, "screensChanged:", NSApplicationDidChangeScreenParametersNotification, None
        )
        self.screens_changed()

    def screens_changed(self) -> None:
        screen = notch_screen()
        self._notch = locate(screen) if screen is not None else None
        name = str(screen.localizedName()) if screen is not None else None
        if name != self.display:
            log.info("notch: %s", f"on {name}" if name else "no notched display; hidden")
        self.display = name
        self._layout()

    def _apply(self, snap: Snapshot) -> None:
        try:
            self._snapshot = snap
            self._layout()
        except Exception:
            log.exception("notch update failed")

    def _layout(self) -> None:
        cfg = self.cfg

        def measure(runs) -> float:
            return runs_string(runs, cfg.colors, cfg.dim_alpha).size().width

        runs = notch.fit(self._snapshot.title, cfg.labels, notch.max_text_width(cfg.max_width), measure)
        left = notch.left_text(self._snapshot)
        if not (runs or left) or self._notch is None:
            self._panel.orderOut_(None)
            return
        self._text = runs_string(runs, cfg.colors, cfg.dim_alpha) if runs else None
        if left:
            # Grey, like the bar's plugin area: the sessions, not the count, should catch the eye.
            attrs = {
                NSFontAttributeName: NSFont.menuBarFontOfSize_(0),
                NSForegroundColorAttributeName: NSColor.secondaryLabelColor(),
            }
            self._left = NSAttributedString.alloc().initWithString_attributes_(left, attrs)
        else:
            self._left = None
        x, y, w, h = notch.ear_frame(
            self._notch,
            self._text.size().width if self._text is not None else None,
            self._left.size().width if self._left is not None else None,
        )
        self._panel.setFrame_display_(NSMakeRect(x, y, w, h), False)
        self._view.setNeedsDisplay_(True)
        self._panel.orderFrontRegardless()

    def draw(self, view) -> None:
        """Black over the notch and the ear: straight sides that flare into the top edge
        through concave shoulders, and rounded bottom corners."""
        try:
            bounds = view.bounds()
            w, h = bounds.size.width, bounds.size.height
            r, s = notch.RADIUS, notch.SHOULDER
            left, right = s, w - s  # the sides; the shoulders flare out from them along the top
            path = NSBezierPath.bezierPath()
            path.moveToPoint_(NSMakePoint(0, h))
            path.curveToPoint_controlPoint1_controlPoint2_(
                NSMakePoint(left, h - s), NSMakePoint(left, h), NSMakePoint(left, h)
            )
            path.lineToPoint_(NSMakePoint(left, r))
            path.appendBezierPathWithArcFromPoint_toPoint_radius_(NSMakePoint(left, 0), NSMakePoint(left + r, 0), r)
            path.lineToPoint_(NSMakePoint(right - r, 0))
            path.appendBezierPathWithArcFromPoint_toPoint_radius_(NSMakePoint(right, 0), NSMakePoint(right, r), r)
            path.lineToPoint_(NSMakePoint(right, h - s))
            path.curveToPoint_controlPoint1_controlPoint2_(
                NSMakePoint(w, h), NSMakePoint(right, h), NSMakePoint(right, h)
            )
            path.closePath()
            NSColor.blackColor().setFill()
            path.fill()
            if self._notch is None:
                return
            frame_x = self._panel.frame().origin.x
            if self._text is not None:
                size = self._text.size()
                self._text.drawAtPoint_(NSMakePoint(notch.text_x(self._notch, frame_x), (h - size.height) / 2))
            if self._left is not None:
                size = self._left.size()
                x = notch.left_text_x(self._notch, frame_x, size.width)
                self._left.drawAtPoint_(NSMakePoint(x, (h - size.height) / 2))
        except Exception:
            log.exception("notch drawing failed")

    def clear_inactive(self) -> None:
        """The dropdown's "Clear N inactive sessions" item."""
        if self.on_clear is not None:
            self.on_clear()

    def open_menu(self, view) -> None:
        try:
            menu = NSMenu.alloc().init()
            menu.setAutoenablesItems_(False)
            fill_menu(menu, self._snapshot, self.cfg.colors, self._target)
            x = notch.text_x(self._notch, self._panel.frame().origin.x) if self._notch else 0
            menu.popUpMenuPositioningItem_atLocation_inView_(None, NSMakePoint(x, 0), view)
        except Exception:
            log.exception("notch menu failed")


# -- the host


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


def run(daemon, ui: NotchApp) -> None:
    """Run the daemon on a worker thread and AppKit (with the notch) here, until
    SIGINT/SIGTERM or the daemon stops."""
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon
    ui.install()
    # As an app the process can be napped, which coalesces timers: the blink and the
    # bar's animation would drift.
    activity = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
        NSActivityUserInitiatedAllowingIdleSystemSleep, "agentbar animates session state"
    )
    loop = asyncio.new_event_loop()
    ui.on_clear = lambda: loop.call_soon_threadsafe(daemon.clear_inactive)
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
