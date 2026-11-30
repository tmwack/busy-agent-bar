import asyncio
import sys

import pytest

from agentbar import menubar
from agentbar.config import Config, MenubarConfig
from agentbar.heads import Frame
from agentbar.menubar import MenubarHead, MenuLine, labels, menu_lines, snapshot
from agentbar.model import Agent, AgentState, Session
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
    snap = snapshot(frame(sessions), MenubarConfig())
    assert title_of(snap) == [
        ("◆", "bab", S.NEEDS_INPUT, False),
        ("◐", "ire", S.WORKING, False),
        ("●", "mt", S.DONE, False),
        ("○", "a", S.IDLE, False),
    ]
    assert len(set(menubar.GLYPHS.values())) == len(S)  # told apart without colour


def test_needs_input_blinks_and_can_be_turned_off():
    sessions = [sess("p", S.NEEDS_INPUT), sess("q", S.WORKING, first_seen=1)]
    off = snapshot(frame(sessions, blink_on=False), MenubarConfig())
    assert [i.dim for i in off.title.items] == [True, False]
    assert menubar.blinking(sessions, MenubarConfig())
    still = MenubarConfig(blink=False)
    assert not any(i.dim for i in snapshot(frame(sessions, blink_on=False), still).title.items)
    assert not menubar.blinking(sessions, still)


def test_label_takes_the_most_active_state_of_session_and_agents():
    s = sess("p", S.DONE, agents=[(S.WORKING, None)])
    [item] = snapshot(frame([s]), MenubarConfig()).title.items
    assert item.state is S.WORKING
    [row] = snapshot(frame([s]), MenubarConfig()).sessions
    assert (row.state, row.top_state) == (S.DONE, S.WORKING)


def test_hidden_sessions_stay_out_and_idle_can_be_hidden():
    sessions = [sess("spare", S.IDLE, active=False), sess("p", S.IDLE, first_seen=1), sess("q", S.DONE, first_seen=2)]
    snap = snapshot(frame(sessions), MenubarConfig())
    assert [i.label for i in snap.title.items] == ["p", "q"]
    assert [r.label for r in snap.sessions] == ["p", "q"]  # the unused spare isn't listed either
    no_idle = snapshot(frame(sessions), MenubarConfig(show_idle=False))
    assert [i.label for i in no_idle.title.items] == ["q"]
    assert len(no_idle.sessions) == 2  # the dropdown still lists it


def test_overflow_keeps_the_most_active_and_counts_the_rest():
    sessions = [
        sess(name, S.IDLE, first_seen=i) for i, name in enumerate(["alpha", "bravo", "charlie", "delta", "echo"])
    ]
    sessions[3].state = S.NEEDS_INPUT
    snap = snapshot(frame(sessions), MenubarConfig(max_sessions=2))
    assert [i.label for i in snap.title.items] == ["a", "d"]  # the oldest idle, the one needing input; first-seen order
    assert snap.title.overflow == 3
    assert len(snap.sessions) == 5


def test_labels_drop_padding_and_number_duplicates():
    sessions = [sess("a", cwd="/w/busy-agent-bar"), sess("b", cwd="/x/busy-agent-bar"), sess("c", cwd="/w/agentbar")]
    assert labels(sessions, 4) == ["bab1", "bab2", "a"]
    assert labels([sess("t", title="One Two Three Four Five")], 4) == ["ottf"]


def test_empty_title_and_menu():
    snap = snapshot(frame([]), MenubarConfig())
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
    snap = snapshot(f, MenubarConfig(), home="/home/me")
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
    assert menubar.plugin_line(elements, {"command": "/bin/x", "error": None}) == ("a b c", None)
    assert menubar.plugin_line(elements, {"command": "/bin/x", "error": "exit status 3"}) == (None, "exit status 3")
    assert menubar.plugin_line(elements, None) == (None, None)  # plugin off
    snap = snapshot(frame([], plugin_status={"command": "/bin/x", "error": "boom"}), MenubarConfig())
    assert menu_lines(snap, 0)[-1] == MenuLine("⚠ Plugin failed: boom")


def test_snapshot_carries_the_plugins_notch_text():
    assert snapshot(frame([], plugin_notch="5.8M"), MenubarConfig()).plugin_notch == "5.8M"
    assert snapshot(frame([]), MenubarConfig()).plugin_notch is None


def test_bar_line_and_demo():
    assert menubar.bar_line(None) is None  # no bar head
    assert menubar.bar_line({"blocked": False, "reachable": False}) == "BUSY Bar: unreachable"
    assert menubar.bar_line({"blocked": False, "reachable": True}) == "BUSY Bar: ok"
    assert menu_lines(snapshot(frame([], demo=True), MenubarConfig()), 0)[0].text.startswith("Demo playing")


def test_title_runs_with_and_without_labels():
    items = (menubar.TitleItem(S.NEEDS_INPUT, "bab", dim=True), menubar.TitleItem(S.DONE, "mt"))
    text = "".join(r.text for r in menubar.title_runs(items, 2))
    assert text == "◆ bab  ● mt  +2"
    assert "".join(r.text for r in menubar.title_runs(items, 2, labels=False)) == "◆ ● +2"
    assert menubar.title_runs((), 3) == (menubar.Run("+3", "more"),)
    assert menubar.title_runs((), 0) == ()
    glyph = menubar.title_runs(items, 0)[0]
    assert (glyph.role, glyph.state, glyph.dim) == ("glyph", S.NEEDS_INPUT, True)


@pytest.mark.parametrize(("seconds", "text"), [(-1, "0s"), (59, "59s"), (60, "1m"), (7200, "2h"), (90000, "1d")])
def test_age(seconds, text):
    assert menubar.age(seconds) == text


def test_head_publishes_only_changes_and_asks_for_blink_frames():
    published = []
    head = MenubarHead(Config(), published.append)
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
    assert head.periods([sess("p", S.WORKING)]) == []
    assert head.status() == {"shown": 1}


TODAY = UsageSummary(
    claude_code=Tokens(input=616, output=292_877, cache_write=731_069, cache_read=50_010_027),
    opencode=Tokens(input=2_000, output=40_000, cache_write=60_000, cache_read=3_986_254),
)


def test_usage_line_breaks_tokens_down_by_kind_and_harness():
    assert menubar.usage_line(TODAY) == MenuLine(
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
            MenuLine(menubar.CACHE_NOTE),
        ),
    )


def test_usage_line_names_tokens_without_a_breakdown_and_skips_idle_harnesses():
    line = menubar.usage_line(UsageSummary(opencode=Tokens(cache_read=90, other=10)))
    assert [x.text if x else None for x in line.submenu] == [
        "Cache reads: 90 (90%)",
        "Cache writes: 0 (0%)",
        "Output: 0 (0%)",
        "Fresh input: 0 (0%)",
        "Not broken down: 10 (10%)",
        None,
        "OpenCode: 100",
        None,
        menubar.CACHE_NOTE,
        menubar.OTHER_NOTE,
    ]
    assert menubar.usage_line(UsageSummary()) == MenuLine("Tokens today: 0")  # nothing to break down


@pytest.mark.parametrize(
    ("n", "total", "text"), [(98, 100, "98%"), (14, 1000, "1.4%"), (1, 10**6, "<0.1%"), (0, 5, "0%")]
)
def test_share(n, total, text):
    assert menubar.share(n, total) == text


def test_usage_replaces_the_tokens_plugin_line_in_the_menu():
    tokens = {"900": {"type": "text", "x": 0, "y": 3, "text": "55M"}}
    plugin = {"command": "built-in tokens", "error": None}
    snap = snapshot(frame([], plugin_elements=tokens, plugin_status=plugin, usage=TODAY), MenubarConfig())
    assert snap.plugin is None and snap.usage == TODAY
    assert menu_lines(snap, 0)[-1] == menubar.usage_line(TODAY)
    # A command plugin keeps its own line; the tokens line follows it.
    clock = {"900": {"type": "text", "x": 0, "y": 3, "text": "9:41"}}
    snap = snapshot(
        frame([], plugin_elements=clock, plugin_status={"command": "/bin/clock", "error": None}, usage=TODAY),
        MenubarConfig(),
    )
    assert [x.text for x in menu_lines(snap, 0)[-2:]] == ["9:41", "Tokens today: 55M"]
    # Not counted yet: no tokens line beyond the plugin's.
    snap = snapshot(frame([], plugin_elements=tokens, plugin_status=plugin), MenubarConfig())
    assert menu_lines(snap, 0)[-1] == MenuLine("Tokens today: 55M") and snap.usage is None


def test_head_republishes_only_when_the_counts_change():
    published = []
    head = MenubarHead(Config(), published.append)

    async def go():
        await head.show(frame([], usage=TODAY))
        await head.show(frame([], usage=UsageSummary(TODAY.claude_code, TODAY.opencode)))  # equal: not published
        await head.show(frame([], usage=UsageSummary(TODAY.claude_code, Tokens(output=1))))

    asyncio.run(go())
    assert [p.usage.all.total for p in published] == [TODAY.all.total, TODAY.claude_code.total + 1]


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_title_and_menu():
    AppKit = pytest.importorskip("AppKit")
    from agentbar.menubar_app import MenubarApp, state_color

    app = MenubarApp(MenubarConfig(colors={S.WORKING: "#112233"}))
    snap = snapshot(
        frame([sess("p", S.NEEDS_INPUT, agents=[(S.WORKING, None)]), sess("q", S.DONE, first_seen=1)]),
        MenubarConfig(max_sessions=1),
    )
    assert str(app._title_string(snap.title).string()) == "◆ p  +1"
    assert str(app._title_string(menubar.Title()).string()) == menubar.EMPTY_GLYPH
    custom = state_color(S.WORKING, app.cfg.colors)
    assert round(custom.redComponent() * 255) == 0x11 and round(custom.blueComponent() * 255) == 0x33
    menu = AppKit.NSMenu.alloc().init()
    app._snapshot = snap
    app.fill_menu(menu)
    titles = [str(menu.itemAtIndex_(i).title()) for i in range(menu.numberOfItems())]
    assert titles[0].startswith("p   needs input") and titles[1] == "explore   working"
    assert menu.itemAtIndex_(0).image() is not None and menu.itemAtIndex_(1).indentationLevel() == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
def test_appkit_menu_has_the_usage_submenu():
    AppKit = pytest.importorskip("AppKit")
    from agentbar.menubar_app import MenubarApp

    app = MenubarApp(MenubarConfig())
    app._snapshot = snapshot(frame([], usage=TODAY), MenubarConfig())
    menu = AppKit.NSMenu.alloc().init()
    app.fill_menu(menu)
    item = menu.itemAtIndex_(menu.numberOfItems() - 1)
    assert str(item.title()) == "Tokens today: 55M" and item.hasSubmenu()
    sub = item.submenu()
    assert str(sub.itemAtIndex_(0).title()) == "Cache reads: 53M (98%)"
    assert sub.itemAtIndex_(4).isSeparatorItem() and not sub.autoenablesItems()
