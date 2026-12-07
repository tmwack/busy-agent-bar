import asyncio
import sys

import pytest

from agentbar import notch
from agentbar.config import Config, NotchConfig
from agentbar.heads import Frame
from agentbar.model import Agent, AgentState, Session
from agentbar.notch import MenuLine, NotchHead, labels, menu_lines, snapshot
from agentbar.usage import Tokens, UsageSummary

S = AgentState


def sess(sid, state=S.WORKING, cwd=None, first_seen=0.0, title=None, agents=(), active=True, source="claude-code"):
    s = Session(
        source,
        sid,
        first_seen=first_seen,
        last_event=first_seen,
        state=state,
        state_since=100.0,
        cwd=cwd or f"/w/{sid}",
        title=title,
        active=active,
    )
    for i, (agent_state, ended) in enumerate(agents):
        s.agents[f"a{i}"] = Agent(f"a{i}", first_seen=i, state=agent_state, agent_type="explore", ended_at=ended)
    return s


def frame(sessions, blink_on=True, **kw):
    return Frame(sessions=sessions, now=160.0, blink_on=blink_on, shimmer_phase=0, **kw)


def title_of(snap):
    return [(i.glyph, i.label, i.state, i.dim) for i in snap.title.items]


def test_one_glyph_and_label_per_session_with_a_shape_per_state():
    sessions = [
        sess("busy-agent-bar", S.NEEDS_INPUT, first_seen=1),
        sess("istari-rfc-equivalency", S.WORKING, first_seen=2),
        sess("mcpTenancy", S.DONE, first_seen=3),
        sess("agentbar", S.IDLE, first_seen=4),
    ]
    snap = snapshot(frame(sessions), NotchConfig(max_sessions=4))  # one per state; the default shows 3
    assert title_of(snap) == [
        ("◆", "bab", S.NEEDS_INPUT, False),
        ("◐", "ire", S.WORKING, False),
        ("●", "mt", S.DONE, False),
        ("○", "a", S.IDLE, False),
    ]
    assert len(set(notch.GLYPHS.values())) == len(S)  # told apart without colour


def test_needs_input_blinks_and_can_be_turned_off():
    sessions = [sess("p", S.NEEDS_INPUT), sess("q", S.WORKING, first_seen=1)]
    off = snapshot(frame(sessions, blink_on=False), NotchConfig())
    assert [i.dim for i in off.title.items] == [True, False]
    assert notch.blinking(sessions, NotchConfig())
    still = NotchConfig(blink=False)
    assert not any(i.dim for i in snapshot(frame(sessions, blink_on=False), still).title.items)
    assert not notch.blinking(sessions, still)


def test_label_takes_the_most_active_state_of_session_and_agents():
    s = sess("p", S.DONE, agents=[(S.WORKING, None)])
    [item] = snapshot(frame([s]), NotchConfig()).title.items
    assert item.state is S.WORKING
    [row] = snapshot(frame([s]), NotchConfig()).sessions
    assert (row.state, row.top_state) == (S.DONE, S.WORKING)


def test_hidden_sessions_stay_out_and_idle_can_be_hidden():
    sessions = [sess("spare", S.IDLE, active=False), sess("p", S.IDLE, first_seen=1), sess("q", S.DONE, first_seen=2)]
    snap = snapshot(frame(sessions), NotchConfig())
    assert [i.label for i in snap.title.items] == ["p", "q"]
    assert [r.label for r in snap.sessions] == ["p", "q"]  # the unused spare isn't listed either
    no_idle = snapshot(frame(sessions), NotchConfig(show_idle=False))
    assert [i.label for i in no_idle.title.items] == ["q"]
    assert len(no_idle.sessions) == 2  # the dropdown still lists it


def test_overflow_keeps_the_most_active_and_counts_the_rest():
    sessions = [
        sess(name, S.IDLE, first_seen=i) for i, name in enumerate(["alpha", "bravo", "charlie", "delta", "echo"])
    ]
    sessions[3].state = S.NEEDS_INPUT
    snap = snapshot(frame(sessions), NotchConfig(max_sessions=2))
    assert [i.label for i in snap.title.items] == ["a", "d"]  # the oldest idle, the one needing input; first-seen order
    assert snap.title.overflow == 3
    assert len(snap.sessions) == 5


def test_labels_drop_padding_and_number_duplicates():
    sessions = [sess("a", cwd="/w/busy-agent-bar"), sess("b", cwd="/x/busy-agent-bar"), sess("c", cwd="/w/agentbar")]
    assert labels(sessions, 4) == ["bab1", "bab2", "a"]
    assert labels([sess("t", title="One Two Three Four Five")], 4) == ["ottf"]


def test_empty_title_and_menu():
    snap = snapshot(frame([]), NotchConfig())
    assert snap.title.items == () and snap.title.overflow == 0
    assert menu_lines(snap, 0) == [MenuLine("No sessions")]


def test_menu_lists_sessions_agents_plugin_and_bar(monkeypatch):
    s = sess(
        "p",
        S.DONE,
        cwd="/home/me/src/busy-agent-bar",
        title="refactor",
        agents=[(S.NEEDS_INPUT, None), (S.WORKING, 150.0)],  # the second has ended: not listed
        source="opencode",
    )
    clock = {"900": {"type": "text", "x": 0, "y": 3, "text": "5.8M"}}
    f = frame(
        [s],
        plugin_elements=clock,
        plugin_status={"command": "built-in tokens", "error": None},
        bar={"blocked": True, "reachable": True},
    )
    snap = snapshot(f, NotchConfig(), home="/home/me")
    assert menu_lines(snap, now=100.0 + 125) == [
        MenuLine("r   done 2m   refactor — ~/src/busy-agent-bar   (OpenCode)", S.NEEDS_INPUT),
        MenuLine("explore   needs input", S.NEEDS_INPUT, indent=1),
        None,
        MenuLine("Tokens today: 5.8M"),
        MenuLine("BUSY Bar: yielding to the BUSY timer"),
    ]


def test_plugin_line_joins_text_in_reading_order_and_reports_errors():
    elements = {
        "901": {"type": "text", "x": 8, "y": 0, "text": "b"},
        "900": {"type": "text", "x": 0, "y": 0, "text": "a"},
        "902": {"type": "rectangle", "x": 0, "y": 14},
        "903": {"type": "text", "x": 0, "y": 9, "text": "c"},
    }
    assert notch.plugin_line(elements, {"command": "/bin/x", "error": None}) == ("a b c", None)
    assert notch.plugin_line(elements, {"command": "/bin/x", "error": "exit status 3"}) == (None, "exit status 3")
    assert notch.plugin_line(elements, None) == (None, None)  # plugin off
    snap = snapshot(frame([], plugin_status={"command": "/bin/x", "error": "boom"}), NotchConfig())
    assert menu_lines(snap, 0)[-1] == MenuLine("⚠ Plugin failed: boom")


def test_snapshot_carries_the_plugins_notch_text():
    assert snapshot(frame([], plugin_notch="5.8M"), NotchConfig()).plugin_notch == "5.8M"
    assert snapshot(frame([]), NotchConfig()).plugin_notch is None


def test_bar_line_and_demo():
    assert notch.bar_line(None) is None  # no bar head
    assert notch.bar_line({"blocked": False, "reachable": False}) == "BUSY Bar: unreachable"
    assert notch.bar_line({"blocked": False, "reachable": True}) == "BUSY Bar: ok"
    assert menu_lines(snapshot(frame([], demo=True), NotchConfig()), 0)[0].text.startswith("Demo playing")


def test_title_runs_with_and_without_labels():
    items = (notch.TitleItem(S.NEEDS_INPUT, "bab", dim=True), notch.TitleItem(S.DONE, "mt"))
    text = "".join(r.text for r in notch.title_runs(items, 2))
    assert text == "◆ bab  ● mt  +2"
    assert "".join(r.text for r in notch.title_runs(items, 2, labels=False)) == "◆ ● +2"
    assert notch.title_runs((), 3) == (notch.Run("+3", "more"),)
    assert notch.title_runs((), 0) == ()
    glyph = notch.title_runs(items, 0)[0]
    assert (glyph.role, glyph.state, glyph.dim) == ("glyph", S.NEEDS_INPUT, True)


@pytest.mark.parametrize(("seconds", "text"), [(-1, "0s"), (59, "59s"), (60, "1m"), (7200, "2h"), (90000, "1d")])
def test_age(seconds, text):
    assert notch.age(seconds) == text


def test_head_publishes_only_changes_and_asks_for_blink_frames():
    published = []
    head = NotchHead(Config(), published.append)
    sessions = [sess("p", S.NEEDS_INPUT)]

    async def go():
        await head.show(frame(sessions, blink_on=True))
        await head.show(frame(sessions, blink_on=True))  # same: not published
        await head.show(frame(sessions, blink_on=False))
        head.invalidate()
        await head.show(frame(sessions, blink_on=False))  # forced

    asyncio.run(go())
    assert [p.title.items[0].dim for p in published] == [False, True, True]
    assert head.periods(sessions) == [Config().timing.blink_period_s / 2]
    assert head.periods([sess("p", S.DONE)]) == []  # nothing moves: no frames
    assert head.status() == {"shown": 1}


TODAY = UsageSummary(
    claude_code=Tokens(input=616, output=292_877, cache_write=731_069, cache_read=50_010_027),
    opencode=Tokens(input=2_000, output=40_000, cache_write=60_000, cache_read=3_986_254),
)


def test_usage_line_breaks_tokens_down_by_kind_and_harness():
    assert notch.usage_line(TODAY) == MenuLine(
        "Tokens today: 55M",
        submenu=(
            MenuLine("Cache reads: 53M (98%)"),
            MenuLine("Cache writes: 791k (1.4%)"),
            MenuLine("Output: 332k (0.6%)"),
            MenuLine("Fresh input: 2.6k (<0.1%)"),
            None,
            MenuLine("Claude Code: 51M"),
            MenuLine("OpenCode: 4.0M"),
            None,
            MenuLine(notch.CACHE_NOTE),
        ),
    )


def test_usage_line_names_tokens_without_a_breakdown_and_skips_idle_harnesses():
    line = notch.usage_line(UsageSummary(opencode=Tokens(cache_read=90, other=10)))
    assert [x.text if x else None for x in line.submenu] == [
        "Cache reads: 90 (90%)",
        "Cache writes: 0 (0%)",
        "Output: 0 (0%)",
        "Fresh input: 0 (0%)",
        "Not broken down: 10 (10%)",
        None,
        "OpenCode: 100",
        None,
        notch.CACHE_NOTE,
        notch.OTHER_NOTE,
    ]
    assert notch.usage_line(UsageSummary()) == MenuLine("Tokens today: 0")  # nothing to break down


@pytest.mark.parametrize(
    ("n", "total", "text"), [(98, 100, "98%"), (14, 1000, "1.4%"), (1, 10**6, "<0.1%"), (0, 5, "0%")]
)
def test_share(n, total, text):
    assert notch.share(n, total) == text


def test_usage_replaces_the_tokens_plugin_line_in_the_menu():
    tokens = {"900": {"type": "text", "x": 0, "y": 3, "text": "55M"}}
    plugin = {"command": "built-in tokens", "error": None}
    snap = snapshot(frame([], plugin_elements=tokens, plugin_status=plugin, usage=TODAY), NotchConfig())
    assert snap.plugin is None and snap.usage == TODAY
    assert menu_lines(snap, 0)[-1] == notch.usage_line(TODAY)
    # A command plugin keeps its own line; the tokens line follows it.
    clock = {"900": {"type": "text", "x": 0, "y": 3, "text": "9:41"}}
    snap = snapshot(
        frame([], plugin_elements=clock, plugin_status={"command": "/bin/clock", "error": None}, usage=TODAY),
        NotchConfig(),
    )
    assert [x.text for x in menu_lines(snap, 0)[-2:]] == ["9:41", "Tokens today: 55M"]
    # Not counted yet: no tokens line beyond the plugin's.
    snap = snapshot(frame([], plugin_elements=tokens, plugin_status=plugin), NotchConfig())
    assert menu_lines(snap, 0)[-1] == MenuLine("Tokens today: 55M") and snap.usage is None


def test_head_republishes_only_when_the_counts_change():
    published = []
    head = NotchHead(Config(), published.append)

    async def go():
        await head.show(frame([], usage=TODAY))
        await head.show(frame([], usage=UsageSummary(TODAY.claude_code, TODAY.opencode)))  # equal: not published
        await head.show(frame([], usage=UsageSummary(TODAY.claude_code, Tokens(output=1))))

    asyncio.run(go())
    assert [p.usage.all.total for p in published] == [TODAY.all.total, TODAY.claude_code.total + 1]


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_title_and_menu():
    AppKit = pytest.importorskip("AppKit")
    from agentbar.notch_app import fill_menu, runs_string, state_color

    colors = {S.WORKING: "#112233"}
    snap = snapshot(
        frame([sess("p", S.NEEDS_INPUT, agents=[(S.WORKING, None)]), sess("q", S.DONE, first_seen=1)]),
        NotchConfig(max_sessions=1),
    )
    runs = notch.title_runs(snap.title.items, snap.title.overflow)
    assert str(runs_string(runs, colors, 0.3).string()) == "◆ p  +1"
    custom = state_color(S.WORKING, colors)
    assert round(custom.redComponent() * 255) == 0x11 and round(custom.blueComponent() * 255) == 0x33
    menu = AppKit.NSMenu.alloc().init()
    fill_menu(menu, snap, colors)
    titles = [str(menu.itemAtIndex_(i).title()) for i in range(menu.numberOfItems())]
    assert titles[0].startswith("p   needs input") and titles[1] == "explore   working"
    assert menu.itemAtIndex_(0).image() is not None and menu.itemAtIndex_(1).indentationLevel() == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_menu_has_the_usage_submenu():
    AppKit = pytest.importorskip("AppKit")
    from agentbar.notch_app import fill_menu

    menu = AppKit.NSMenu.alloc().init()
    fill_menu(menu, snapshot(frame([], usage=TODAY), NotchConfig()), {})
    item = menu.itemAtIndex_(menu.numberOfItems() - 1)
    assert str(item.title()) == "Tokens today: 55M" and item.hasSubmenu()
    sub = item.submenu()
    assert str(sub.itemAtIndex_(0).title()) == "Cache reads: 53M (98%)"
    assert sub.itemAtIndex_(4).isSeparatorItem() and not sub.autoenablesItems()


def test_a_working_glyph_turns_clockwise_on_the_frame_clock():
    sessions = [sess("p", S.WORKING), sess("q", S.DONE, first_seen=1)]
    cfg = NotchConfig()  # a quarter turn every 0.5 s
    glyphs = [snapshot(frame(sessions, mono=t), cfg).title.items[0].glyph for t in (0.0, 0.5, 1.0, 1.5, 2.0)]
    assert glyphs == ["◐", "◓", "◑", "◒", "◐"]
    assert snapshot(frame(sessions, mono=0.7), cfg).title.items[1].glyph == "●"  # only working turns
    # Between quarter turns nothing changes, so the head doesn't republish.
    assert snapshot(frame(sessions, mono=0.6), cfg) == snapshot(frame(sessions, mono=0.9), cfg)
    # Nothing working: the clock doesn't change the snapshot at all.
    still = [sess("q", S.DONE)]
    assert snapshot(frame(still, mono=0.0), cfg) == snapshot(frame(still, mono=3.7), cfg)
    assert snapshot(frame(sessions, mono=1.0), NotchConfig(spin=False)).title.items[0].glyph == "◐"


def test_the_head_asks_for_spin_frames_only_while_something_shown_works():
    head = NotchHead(Config(), lambda snap: None)
    assert head.periods([sess("p", S.WORKING)]) == [0.5]
    assert head.periods([sess("p", S.WORKING), sess("q", S.NEEDS_INPUT, first_seen=1)]) == [
        Config().timing.blink_period_s / 2,
        0.5,
    ]
    assert head.periods([sess("p", S.WORKING, active=False)]) == []  # hidden: not shown
    cfg = Config()
    cfg.notch.spin = False
    assert NotchHead(cfg, lambda snap: None).periods([sess("p", S.WORKING)]) == []


def test_spin_glyphs_are_distinct_and_start_from_the_working_glyph():
    assert notch.SPIN[0] == notch.GLYPHS[S.WORKING] and len(set(notch.SPIN)) == 4
    assert not set(notch.SPIN[1:]) & set(notch.GLYPHS.values())  # never mistaken for another state


def test_a_projects_emoji_replaces_its_initials():
    emojis = {"/w/busy-agent-bar": "🦀"}
    sessions = [
        sess("a", cwd="/w/busy-agent-bar"),
        sess("b", cwd="/w/busy-agent-bar/src", first_seen=1),  # a folder below it
        sess("c", cwd="/w/istari-rfc", first_seen=2),  # no emoji: initials
    ]
    assert labels(sessions, 4, emojis) == ["🦀1", "🦀2", "ir"]
    snap = snapshot(frame(sessions), NotchConfig(emojis=emojis))
    assert [i.label for i in snap.title.items] == ["🦀1", "🦀2", "ir"]
    assert [r.label for r in snap.sessions] == ["🦀1", "🦀2", "ir"]  # the dropdown too
    assert labels(sessions, 4) == ["bab", "s", "ir"]  # no emojis: each folder's initials, as before


def test_an_emoji_in_the_sessions_name_comes_first():
    emojis = {"/w/busy-agent-bar": "🦀"}
    sessions = [
        sess("a", cwd="/w/busy-agent-bar", title="🐝 agentbar"),  # its own emoji beats the folder's
        sess("b", cwd="/w/busy-agent-bar", first_seen=1),  # the folder's
        sess("c", cwd="/w/agentic-src", first_seen=2, title="📰 e-ink dashboard"),
        sess("d", cwd="/w/agentic-src", first_seen=3, title="Payments refactor"),  # no emoji: initials
    ]
    assert labels(sessions, 4, emojis) == ["🐝", "🦀", "📰", "pr"]


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_the_default_notch_fits_three_labelled_sessions():
    pytest.importorskip("AppKit")
    from agentbar.notch_app import runs_string

    cfg = NotchConfig()
    for names in (("bab", "ire", "mt"), ("🐝", "📰", "🧪"), ("🐝1", "🐝2", "📰"), ("bab1", "bab2", "bab3")):
        items = [
            notch.TitleItem(state, name) for state, name in zip((S.WORKING, S.NEEDS_INPUT, S.DONE), names, strict=True)
        ]
        runs = notch.fit(
            notch.Title(tuple(items)),
            True,
            notch.max_text_width(cfg.max_width),
            lambda r: runs_string(r, {}, 0.3).size().width,
        )
        assert [r.text.strip() for r in runs if r.role == "label"] == list(names), names


def test_warnings_come_first_in_the_dropdowns_footer():
    warning = "the OpenCode plugin is from agentbar 0.2.3, agentbar is 0.2.4: run agentbar install"
    snap = snapshot(frame([], warnings=(warning,), bar={"blocked": False, "reachable": True}), NotchConfig())
    lines = menu_lines(snap, 0)
    assert lines[-2:] == [MenuLine(f"⚠ T{warning[1:]}"), MenuLine("BUSY Bar: ok")]


def test_the_clear_item_shows_only_when_something_is_clearable():
    assert all(not (line and line.action) for line in menu_lines(snapshot(frame([]), NotchConfig()), 0))
    lines = menu_lines(snapshot(frame([], clearable=2), NotchConfig()), 0)
    assert lines[-1] == MenuLine("Clear 2 inactive sessions", action=notch.CLEAR_ACTION)
    assert menu_lines(snapshot(frame([], clearable=1), NotchConfig()), 0)[-1].text == "Clear 1 inactive session"


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_clear_item_calls_back():
    AppKit = pytest.importorskip("AppKit")
    from agentbar.notch_app import NotchApp, fill_menu

    app = NotchApp(NotchConfig())
    cleared = []
    app.on_clear = lambda: cleared.append(1)
    menu = AppKit.NSMenu.alloc().init()
    fill_menu(menu, snapshot(frame([], clearable=1), NotchConfig()), {}, app._target)
    item = menu.itemAtIndex_(menu.numberOfItems() - 1)
    assert str(item.title()) == "Clear 1 inactive session" and item.target() is app._target
    menu.performActionForItemAtIndex_(menu.numberOfItems() - 1)  # as a click does
    assert cleared == [1]
