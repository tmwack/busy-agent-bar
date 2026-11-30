"""The notch head, minus AppKit: a black "ear" on the right of the MacBook notch,
showing the same glyphs and labels as the status item, and one on the left for the
plugin's notch text when it has one (only the tokens built-in does: today's count, such
as 5.8M). notch_app.py draws them; this module fits the text to the room right of the
notch and works out the shape's frame.

The shape covers the whole notch, a little wider and as deep as the menubar, with the
ear on its right, rather than starting at the notch's edge. The notch's real height is
a fraction of a point off any round number in scaled display modes (1 pt is about 1.74
physical pixels at the 13" Air's default "looks like 1470x956"), so an ear that
merely meets the notch shows a step where the notch's rounded corner peeks out. Drawn
over the whole notch, every visible edge is ours.

The left ear stays short (the token count is at most four characters) because it
covers the end of the frontmost app's menus. Screens without a notch show nothing; the
status item covers those.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .config import Config
from .menubar import Run, Snapshot, SnapshotHead, Title, title_runs

OUTSET = 3.0  # without an ear, the shape's side sits this far outside the notch's, so the notch's edge stays hidden
PAD = 8.0  # between the notch and the text, and after the text
SHOULDER = 6.0  # the concave curves where the shape's sides meet the top of the screen
RADIUS = 10.0  # the shape's rounded bottom corners


def fit(title: Title, labels: bool, max_text_width: float, measure: Callable[[tuple[Run, ...]], float]):
    """Runs that fit max_text_width: every session with labels, else glyphs only, else
    the least active sessions move into the "+N" one at a time. Empty when there is
    nothing to show."""
    items, overflow = list(title.items), title.overflow
    if not items and not overflow:
        return ()
    if labels:
        runs = title_runs(items, overflow, labels=True)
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


class NotchHead(SnapshotHead):
    name = "notch"

    def __init__(
        self, cfg: Config, publish: Callable[[Snapshot], None], ui_status: Callable[[], dict] | None = None
    ) -> None:
        super().__init__(cfg.notch, cfg.timing, publish, ui_status)
