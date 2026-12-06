import asyncio
import sys

import pytest

from agentbar import notch
from agentbar.config import Config
from agentbar.heads import Frame
from agentbar.model import AgentState, Session
from agentbar.notch import Notch, NotchHead, Title, TitleItem, ear_frame, fit

S = AgentState


def text(runs):
    return "".join(r.text for r in runs)


def measure(runs):
    return len(text(runs))  # one point per character


TITLE = Title((TitleItem(S.IDLE, "bab"), TitleItem(S.NEEDS_INPUT, "ire"), TitleItem(S.WORKING, "mt")))


def test_labels_when_they_fit():
    assert text(fit(TITLE, True, 20, measure)) == "○ bab  ◆ ire  ◐ mt"  # 18 characters


def test_glyphs_only_when_labels_dont_fit_or_are_off():
    assert text(fit(TITLE, True, 17, measure)) == "○ ◆ ◐"
    assert text(fit(TITLE, False, 100, measure)) == "○ ◆ ◐"


def test_least_active_newest_sessions_go_into_the_overflow():
    assert text(fit(TITLE, True, 5, measure)) == "○ ◆ ◐"  # glyphs alone fit
    assert text(fit(TITLE, True, 4, measure)) == "◆ +2"  # idle went first, then working
    assert text(fit(TITLE, True, 1, measure)) == "+3"  # nothing fits: the count alone
    tie = Title((TitleItem(S.DONE, "a"), TitleItem(S.WORKING, "b"), TitleItem(S.DONE, "c")))
    glyphs = lambda runs: sum(r.role == "glyph" for r in runs)  # noqa: E731 - room for two glyphs, "+N" free
    assert [r.state for r in fit(tie, False, 2, glyphs) if r.role == "glyph"] == [S.DONE, S.WORKING]  # the newer went


def test_nothing_to_show_draws_no_ear():
    assert fit(Title(), True, 100, measure) == ()
    assert text(fit(Title((), 2), True, 100, measure)) == "+2"


AIR = Notch(left=645.5, right=824.5, top=956.0, height=33.0)  # a 13" Air at "looks like 1470x956"


def test_shape_covers_the_whole_notch_and_ends_at_max_width():
    x, y, w, h = ear_frame(AIR, notch.max_text_width(110))
    assert x == 645.5 - notch.OUTSET - notch.SHOULDER  # the notch's left edge stays hidden
    assert (y, h) == (923.0, 33.0)  # as deep as the menubar
    assert x + w == pytest.approx(824.5 + 110)  # max_width counts from the notch's right edge
    assert x + notch.text_x(AIR, x) == 824.5 + notch.PAD  # text starts just right of the notch


def test_left_ear_holds_the_plugins_notch_text():
    x, _, w, _ = ear_frame(AIR, None, 30.0)
    assert x == 645.5 - notch.PAD - 30.0 - notch.PAD - notch.SHOULDER
    assert x + w == 824.5 + notch.OUTSET + notch.SHOULDER  # no sessions: the right side ends past the notch
    assert x + notch.left_text_x(AIR, x, 30.0) + 30.0 == 645.5 - notch.PAD  # the text ends just left of the notch
    both_x, _, both_w, _ = ear_frame(AIR, 50.0, 30.0)
    assert (both_x, both_x + both_w) == (x, 824.5 + notch.PAD + 50.0 + notch.PAD + notch.SHOULDER)


def test_left_text_only_when_the_plugin_gives_one():
    from agentbar.notch import Snapshot

    assert notch.left_text(Snapshot(Title(), plugin_notch="5.8M")) == "5.8M"
    assert notch.left_text(Snapshot(Title())) is None  # the clock, a command, or the plugin off


def test_head_uses_the_notch_section_and_reports_the_display():
    cfg = Config()
    cfg.notch.max_sessions = 1
    published = []
    head = NotchHead(cfg, published.append, lambda: {"display": "Built-in Retina Display"})
    sessions = [
        Session("cc", f"s{i}", first_seen=i, last_event=i, state=S.WORKING, cwd=f"/w/p{i}", active=True)
        for i in range(2)
    ]
    asyncio.run(head.show(Frame(sessions, now=0, blink_on=True, shimmer_phase=0)))
    [snap] = published
    assert len(snap.title.items) == 1 and snap.title.overflow == 1
    assert len(snap.sessions) == 2  # the dropdown lists every session
    assert head.status() == {"shown": 1, "display": "Built-in Retina Display"}


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_ear_lays_out_beside_the_notch():
    pytest.importorskip("AppKit")
    from agentbar.notch import Snapshot
    from agentbar.notch_app import NotchApp

    app = NotchApp(Config().notch)
    app.install()
    try:
        app._notch = AIR  # whatever this machine has
        app._apply(Snapshot(TITLE))
        frame = app._panel.frame()
        # AppKit snaps the window to whole points.
        assert abs(frame.origin.x - (645.5 - notch.OUTSET - notch.SHOULDER)) <= 1 and frame.size.height == 33.0
        assert frame.origin.x + frame.size.width <= 824.5 + Config().notch.max_width + 1
        assert app._panel.isVisible()
        app._apply(Snapshot(Title()))
        assert not app._panel.isVisible()  # no sessions and no plugin text: nothing
        app._apply(Snapshot(Title(), plugin_notch="5.8M"))
        frame = app._panel.frame()
        assert app._panel.isVisible() and frame.origin.x < 645.5 - notch.PAD - 20  # the left ear alone
        assert frame.origin.x + frame.size.width <= 824.5 + notch.OUTSET + notch.SHOULDER + 1
    finally:
        app._panel.orderOut_(None)


def test_emoji_labels_are_the_last_labels_to_go():
    items = (
        TitleItem(S.WORKING, "as1"),
        TitleItem(S.WORKING, "as2"),
        TitleItem(S.DONE, "🧪"),
    )
    title = Title(items)

    def measure(runs):  # 8 per glyph or emoji, 6 per letter, as roughly on screen
        return sum(8 if not r.text.strip().isascii() else 6 * len(r.text.strip()) for r in runs)

    def text(runs):
        return "".join(r.text for r in runs)

    assert text(fit(title, True, 100, measure)) == "◐ as1  ◐ as2  ● 🧪"  # all fit
    assert text(fit(title, True, 40, measure)) == "◐  ◐  ● 🧪"  # initials go, the emoji stays
    assert text(fit(title, True, 25, measure)) == "◐ ◐ ●"  # then glyphs only
    no_emoji = Title((TitleItem(S.WORKING, "as1"), TitleItem(S.DONE, "mt")))
    assert text(fit(no_emoji, True, 20, measure)) == "◐ ●"  # straight to glyphs, as before
