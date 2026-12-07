import asyncio
import json
import time

import pytest

from agentbar.config import Config, LayoutConfig, PluginConfig
from agentbar.daemon import FRAME_SLACK_S, Daemon, RecentIds, next_boundary
from agentbar.model import AgentEvent, AgentState, EventKind


@pytest.mark.parametrize(
    ("mono", "period", "wait"),
    [(10.2, 0.5, 0.3), (10.0, 1.0, 1.0), (10.99, 1.0, 0.01), (3.75, 0.5, 0.25)],
)
def test_next_boundary_wakes_just_after_the_frame(mono, period, wait):
    assert next_boundary(mono, period) == pytest.approx(wait + FRAME_SLACK_S)


def test_boundaries_of_different_animations_coincide():
    # Blink (0.5 s) and bounce (1 s) share one clock origin, so every bounce frame is
    # also a blink frame and both changes go out in one draw.
    mono = 41.37
    bounce_frame = mono + next_boundary(mono, 1.0) - FRAME_SLACK_S
    assert (bounce_frame / 0.5) == pytest.approx(round(bounce_frame / 0.5))


class FakeHead:
    def __init__(self, name, periods=()):
        self.name = name
        self.frames = []
        self.resets = 0
        self._periods = list(periods)

    async def reset(self):
        self.resets += 1

    def invalidate(self):
        pass

    async def show(self, frame):
        self.frames.append(frame)

    def periods(self, sessions):
        return self._periods

    def status(self):
        return {"blocked": False, "reachable": True} if self.name == "busybar" else {"shown": 0}


def render_once(d):
    async def go():
        loop = asyncio.ensure_future(d._render_loop())
        await asyncio.sleep(0.05)
        d.stop()
        await loop

    asyncio.run(go())


def test_every_head_gets_the_same_frame():
    bar, menu = FakeHead("busybar"), FakeHead("notch")
    d = Daemon(Config(), [bar, menu])
    d.registry.apply(AgentEvent("cc", "s", EventKind.STATE, time.time(), state=AgentState.WORKING, cwd="/w/p"))
    render_once(d)
    assert bar.frames and bar.frames == menu.frames
    frame = menu.frames[0]
    assert [s.session_id for s in frame.sessions] == ["s"]
    assert frame.bar == {"blocked": False, "reachable": True} and frame.demo is False
    assert d.status()["heads"] == {"busybar": bar.status(), "notch": menu.status()}


def test_notch_only_has_no_bar():
    menu = FakeHead("notch")
    d = Daemon(Config(), [menu])
    render_once(d)
    assert menu.frames[0].bar is None
    assert list(d.status()["heads"]) == ["notch"]

    async def screen():
        writer = Writer()
        await d._handle(Reader(b'{"type": "screen"}\n'), writer)
        return writer.data

    assert json.loads(asyncio.run(screen())) == {"rgb": None}


def test_plugin_runs_for_the_notch_when_the_tiles_fill_the_bar():
    cfg = Config(layout=LayoutConfig(x=0), plugin=PluginConfig(command="echo 9:41"))

    async def go(heads):
        d = Daemon(cfg, heads)
        task = asyncio.ensure_future(d._run_plugin())
        await asyncio.sleep(0.3)
        d.stop()
        await task
        return d

    assert asyncio.run(go([FakeHead("busybar")])).plugin_status is None  # no columns, no notch: off
    d = asyncio.run(go([FakeHead("notch")]))
    assert [e["text"] for e in d._plugin_elements.values()] == ["9:41"]


def test_frame_carries_the_plugins_notch_text():
    menu = FakeHead("notch")
    d = Daemon(Config(), [menu])
    d._plugin_notch = "5.8M"
    render_once(d)
    assert menu.frames[0].plugin_notch == "5.8M"


def test_needs_a_head():
    with pytest.raises(ValueError):
        Daemon(Config(), [])


class Reader:
    def __init__(self, line):
        self.line = line

    async def readline(self):
        return self.line


class Writer:
    def __init__(self):
        self.data = b""

    def write(self, data):
        self.data += data

    async def drain(self):
        pass

    def close(self):
        pass


def test_recent_ids_drop_repeats_and_forget_the_oldest():
    recent = RecentIds(size=2)
    assert not recent.seen("a")
    assert recent.seen("a")
    assert not recent.seen(None) and not recent.seen(None)  # no id: never a repeat
    assert not recent.seen("b")
    assert not recent.seen("c")
    assert not recent.seen("a")  # forgotten after two newer ids


def handle(d, msg):
    asyncio.run(d._handle(Reader(json.dumps(msg).encode() + b"\n"), Writer()))


def test_opencode_messages_apply_once_per_event_id():
    d = Daemon(Config(), [FakeHead("busybar")])
    now = time.time()
    used = {"v": 1, "type": "usage", "source": "opencode", "ts": now, "event_id": "evt_1", "tokens": 100}
    handle(d, used)
    handle(d, used)  # the same event from a second plugin instance
    handle(d, {**used, "event_id": "evt_2", "tokens": 5})
    assert d.opencode_tokens.today() == 105
    payload = {"event": "session.execution.started", "session_id": "ses_1", "cwd": "/w/p"}
    handle(d, {"v": 1, "type": "event", "source": "opencode", "ts": now, "event_id": "evt_3", "payload": payload})
    [s] = d.registry.sessions()
    assert (s.source, s.state, s.cwd, s.pid) == ("opencode", AgentState.WORKING, "/w/p", None)


def test_tokens_builtin_adds_opencode_tokens_for_the_bar_and_the_notch(tmp_path, monkeypatch):
    from agentbar import plugin, usage

    monkeypatch.setattr(usage, "PROJECTS_DIR", tmp_path)  # no Claude Code transcripts
    d = Daemon(Config(plugin=PluginConfig(builtin="tokens")), [FakeHead("notch")])
    d.opencode_tokens.add(5_800_000, time.time())

    async def go():
        task = asyncio.ensure_future(d._run_plugin())
        await asyncio.sleep(0.2)
        d.stop()
        await task

    asyncio.run(go())
    assert [e["text"] for e in d._plugin_elements.values()] == ["5.8M"]
    assert d._plugin_notch == plugin.tokens_notch(5_800_000)


def count_once(d):
    async def go():
        task = asyncio.ensure_future(d._count_tokens())
        await asyncio.sleep(0.2)
        d.stop()
        await task

    asyncio.run(go())


def test_usage_is_counted_for_the_dropdown_without_the_tokens_plugin(tmp_path, monkeypatch):
    from agentbar import usage

    monkeypatch.setattr(usage, "PROJECTS_DIR", tmp_path)  # no Claude Code transcripts
    d = Daemon(Config(plugin=PluginConfig(builtin="clock")), [FakeHead("notch")])
    kinds = {"input": 1, "output": 2, "reasoning": 3, "cache_read": 40, "cache_write": 4}
    handle(d, {"v": 1, "type": "usage", "source": "opencode", "ts": time.time(), "tokens": 50, "kinds": kinds})
    count_once(d)
    assert d.usage == usage.UsageSummary(opencode=usage.Tokens(input=1, output=5, cache_write=4, cache_read=40))


def test_no_separate_count_when_the_tokens_plugin_counts_or_nothing_shows_it():
    for cfg, heads in (
        (Config(plugin=PluginConfig(builtin="tokens")), [FakeHead("notch")]),  # the plugin counts
        (Config(plugin=PluginConfig(builtin="clock")), [FakeHead("busybar")]),  # no dropdown to show it
    ):
        d = Daemon(cfg, heads)
        asyncio.run(asyncio.wait_for(d._count_tokens(), 1))  # returns at once
        assert d.usage is None and d._claude_tokens is None


def test_tokens_plugin_keeps_the_breakdown_and_frames_carry_it(tmp_path, monkeypatch):
    from agentbar import usage

    monkeypatch.setattr(usage, "PROJECTS_DIR", tmp_path)
    notch = FakeHead("notch")
    d = Daemon(Config(plugin=PluginConfig(builtin="tokens")), [notch])
    d.opencode_tokens.add(10, time.time(), {"cache_read": 10})

    async def go():
        task = asyncio.ensure_future(d._run_plugin())
        await asyncio.sleep(0.2)
        d.stop()
        await task

    asyncio.run(go())
    assert d.usage.all == usage.Tokens(cache_read=10)
    d._stop.clear()
    render_once(d)
    assert notch.frames[-1].usage == d.usage


class SlowHead(FakeHead):
    """A head whose show takes a while, as the bar's HTTP draws can."""

    def __init__(self, name, delay):
        super().__init__(name)
        self.delay = delay

    async def show(self, frame):
        await asyncio.sleep(self.delay)
        self.frames.append(frame)


class BrokenHead(FakeHead):
    async def show(self, frame):
        raise RuntimeError("boom")


def run_for(d, seconds):
    async def go():
        loop = asyncio.ensure_future(d._render_loop())
        await asyncio.sleep(seconds)
        d.stop()
        await loop

    asyncio.run(go())


def test_a_slow_head_doesnt_hold_up_the_others():
    slow, fast = SlowHead("busybar", delay=0.3), FakeHead("notch", periods=[0.05])
    d = Daemon(Config(), [slow, fast])
    run_for(d, 0.5)
    assert len(fast.frames) >= 6  # about every 0.05 s, not every 0.3 s
    assert 1 <= len(slow.frames) <= 2  # the slow head got the newest frames, not a backlog
    assert slow.frames[-1].mono > slow.frames[0].mono or len(slow.frames) == 1


def test_a_failing_head_doesnt_stop_the_others():
    good = FakeHead("notch", periods=[0.05])
    d = Daemon(Config(), [BrokenHead("busybar"), good])
    run_for(d, 0.3)
    assert len(good.frames) >= 3


def oc(event, session="ses_1", **payload):
    return {
        "v": 1,
        "type": "event",
        "source": "opencode",
        "ts": time.time(),
        "payload": {"event": event, "session_id": session, "cwd": "/w/agentic-src", **payload},
    }


def test_a_restarted_daemon_remembers_names_you_gave_opencode_sessions():
    first = Daemon(Config(), [FakeHead("notch")])
    handle(first, oc("session.execution.started"))
    handle(first, oc("session.title.generating"))  # OpenCode's auto-title: never remembered
    handle(first, oc("session.renamed", title="Reply with word OK"))
    assert first.names.get("ses_1") is None
    handle(first, oc("session.renamed", title="📰 e-ink dashboard"))  # yours
    handle(first, oc("session.execution.started", session="ses_2"))

    restarted = Daemon(Config(), [FakeHead("notch")])  # same state dir
    handle(restarted, oc("session.tool.called", tool="bash"))
    [s] = restarted.registry.sessions()
    assert s.title == "📰 e-ink dashboard"
    handle(restarted, oc("session.deleted"))
    assert restarted.names.get("ses_1") is None


def test_claude_code_names_arent_remembered():
    d = Daemon(Config(), [FakeHead("notch")])
    payload = {"session_id": "c1", "hook_event_name": "UserPromptSubmit", "session_title": "📰 notes", "cwd": "/w"}
    handle(d, {"v": 1, "type": "event", "source": "claude-code", "ts": time.time(), "payload": payload})
    assert d.registry.sessions()[0].title == "📰 notes" and d.names.get("c1") is None


def test_the_daemon_reports_stale_installed_parts_and_logs_them_once(monkeypatch, caplog):
    from agentbar import install

    found = ["the OpenCode plugin is from agentbar 0.2.3, agentbar is 0.2.4: run agentbar install"]
    monkeypatch.setattr(install, "stale_parts", lambda: list(found))
    d = Daemon(Config(), [FakeHead("notch")])
    with caplog.at_level("WARNING"):
        d._check_installed()
        d._check_installed()  # unchanged: not logged again
    assert d.status()["warnings"] == found
    assert [r.getMessage() for r in caplog.records] == found
    render_once(d)
    assert d.heads[0].frames[-1].warnings == tuple(found)
    found.clear()  # agentbar install ran
    d._check_installed()
    assert d.status()["warnings"] == []


def test_clear_request_removes_inactive_sessions_and_the_notch_counts_them():
    notch = FakeHead("notch")
    d = Daemon(Config(), [notch])
    old = time.time() - 600
    d.registry.apply(AgentEvent("opencode", "quiet", EventKind.STATE, old, state=AgentState.DONE, cwd="/w/q"))
    d.registry.apply(AgentEvent("opencode", "busy", EventKind.STATE, old, state=AgentState.WORKING, cwd="/w/b"))
    render_once(d)
    assert notch.frames[-1].clearable == 1

    async def clear():
        writer = Writer()
        await d._handle(Reader(b'{"type": "clear"}\n'), writer)
        return json.loads(writer.data)

    reply = asyncio.run(clear())
    assert [s["session_id"] for s in reply["cleared"]] == ["quiet"] and reply["after_s"] == 300
    assert [s.session_id for s in d.registry.sessions()] == ["busy"]
