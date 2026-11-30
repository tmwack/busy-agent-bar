import asyncio
import json
import time

import pytest

from agentbar.config import Config, LayoutConfig, PluginConfig
from agentbar.daemon import FRAME_SLACK_S, Daemon, next_boundary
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
    bar, menu = FakeHead("busybar"), FakeHead("menubar")
    d = Daemon(Config(), [bar, menu])
    d.registry.apply(AgentEvent("cc", "s", EventKind.STATE, time.time(), state=AgentState.WORKING, cwd="/w/p"))
    render_once(d)
    assert bar.frames and bar.frames == menu.frames
    frame = menu.frames[0]
    assert [s.session_id for s in frame.sessions] == ["s"]
    assert frame.bar == {"blocked": False, "reachable": True} and frame.demo is False
    assert d.status()["heads"] == {"busybar": bar.status(), "menubar": menu.status()}


def test_menubar_only_has_no_bar():
    menu = FakeHead("menubar")
    d = Daemon(Config(), [menu])
    render_once(d)
    assert menu.frames[0].bar is None
    assert list(d.status()["heads"]) == ["menubar"]

    async def screen():
        writer = Writer()
        await d._handle(Reader(b'{"type": "screen"}\n'), writer)
        return writer.data

    assert json.loads(asyncio.run(screen())) == {"rgb": None}


def test_plugin_runs_for_the_menubar_when_the_tiles_fill_the_bar():
    cfg = Config(layout=LayoutConfig(x=0), plugin=PluginConfig(command="echo 9:41"))

    async def go(heads):
        d = Daemon(cfg, heads)
        task = asyncio.ensure_future(d._run_plugin())
        await asyncio.sleep(0.3)
        d.stop()
        await task
        return d

    assert asyncio.run(go([FakeHead("busybar")])).plugin_status is None  # no columns, no menubar: off
    d = asyncio.run(go([FakeHead("menubar")]))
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
