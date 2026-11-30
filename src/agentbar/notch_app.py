"""AppKit side of the notch head: a borderless, transparent panel above the menubar,
drawing a black shape over the whole notch with an ear on its right that holds the
session glyphs, and one on its left for the plugin's notch text (today's tokens) when
there is one. See notch.py for why it covers the notch rather than meeting it.

Clicks pass through everywhere except the ear itself (the window is only as big as
the ear), and clicking the ear opens the same dropdown as the status item. The panel
joins every Space and shows over fullscreen apps, where the strip beside the notch is
black anyway. With no notched screen it hides, and it follows display changes.
"""

from __future__ import annotations

import logging

import objc
from AppKit import (
    NSAppearance,
    NSAppearanceNameDarkAqua,
    NSApplicationDidChangeScreenParametersNotification,
    NSBackingStoreBuffered,
    NSBezierPath,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSMainMenuWindowLevel,
    NSMenu,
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
from Foundation import NSAttributedString, NSMakePoint, NSMakeRect, NSNotificationCenter, NSObject
from PyObjCTools import AppHelper

from . import notch
from .config import NotchConfig
from .menubar import Snapshot, Title
from .menubar_app import fill_menu, runs_string

log = logging.getLogger(__name__)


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

    def open_menu(self, view) -> None:
        try:
            menu = NSMenu.alloc().init()
            menu.setAutoenablesItems_(False)
            fill_menu(menu, self._snapshot, self.cfg.colors)
            x = notch.text_x(self._notch, self._panel.frame().origin.x) if self._notch else 0
            menu.popUpMenuPositioningItem_atLocation_inView_(None, NSMakePoint(x, 0), view)
        except Exception:
            log.exception("notch menu failed")
