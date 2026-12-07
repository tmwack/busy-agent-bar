"""Long-running daemon: Unix-socket event intake + render loop."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import signal
import socket
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from . import __version__, adapters, demo, install, layout, names, plugin, usage, version
from .adapters import opencode
from .config import Config
from .heads import Frame, Head
from .model import EventKind
from .paths import socket_path
from .registry import Registry, inactive

log = logging.getLogger(__name__)


def claim_socket(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        try:
            probe.connect(str(path))
        except OSError:
            path.unlink()  # stale socket from a dead daemon
            return
    raise SystemExit(f"agentbar daemon already running on {path}")


FRAME_SLACK_S = 0.01  # wake just after a frame boundary, never just before it
# The plugin's width when the tiles leave the bar no columns but the notch's dropdown
# shows the plugin as text: the default area's width.
PLUGIN_TEXT_WIDTH = 16


class HeadRunner:
    """Shows frames on one head, one at a time, newest first. The render loop never waits
    for a head, so a slow one (the bar's HTTP draws, up to its 2 s timeout) can't hold up
    another's animation; while a head is busy, only the latest frame waits for it."""

    def __init__(self, head) -> None:
        self.head = head
        self._frame = None
        self._ready = asyncio.Event()

    def offer(self, frame) -> None:
        self._frame = frame  # replaces a frame the head hasn't started on
        self._ready.set()

    async def run(self) -> None:
        while True:
            await self._ready.wait()
            self._ready.clear()
            frame, self._frame = self._frame, None
            try:
                await self.head.show(frame)
            except Exception:  # one head failing must not stop the others
                log.exception("%s head failed to show a frame", self.head.name)


class RecentIds:
    """Event ids seen lately. OpenCode may load the plugin in more than one location,
    and each instance can forward the same server event; the daemon applies it once."""

    def __init__(self, size: int = 4096) -> None:
        self.size = size
        self._ids: OrderedDict[str, None] = OrderedDict()

    def seen(self, event_id: object) -> bool:
        """True if event_id came before; records it otherwise. Messages without an id never repeat."""
        if not isinstance(event_id, str) or not event_id:
            return False
        if event_id in self._ids:
            return True
        self._ids[event_id] = None
        if len(self._ids) > self.size:
            self._ids.popitem(last=False)
        return False


def next_boundary(mono: float, period: float) -> float:
    """Seconds until just after the next multiple of period on the monotonic clock."""
    return (int(mono / period) + 1) * period - mono + FRAME_SLACK_S


class Daemon:
    def __init__(self, cfg: Config, heads: list[Head]) -> None:
        if not heads:
            raise ValueError("the daemon needs at least one head")
        self.cfg = cfg
        self.heads = heads
        self.registry = Registry(
            cfg.timing.done_decay_s, cfg.timing.session_ttl_s, agent_pulse_s=cfg.timing.agent_pulse_s
        )
        layout.region_x(cfg.layout)  # fail fast on a layout that does not fit
        self._demo: Registry | None = None  # rendered instead of the real registry while a demo plays
        self._plugin_elements: dict[str, dict] = {}  # the plugin area's latest drawing
        self.plugin_status: dict | None = None
        self._plugin_notch: str | None = None  # the plugin's text for the notch's left ear, if it has one
        self.opencode_tokens = usage.OpenCodeTokens()
        self.usage: usage.UsageSummary | None = None  # today's tokens by kind, once counted
        self._claude_tokens: usage.TokenCounter | None = None  # made on first use: it reads ~/.claude
        self._recent = RecentIds()
        self.source: str | None = None  # the checkout an editable install runs from, as it was at start
        self.warnings: tuple[str, ...] = ()  # install.stale_parts, checked at start and each refresh_s
        self.names = names.RememberedNames()  # OpenCode session names you set, across restarts
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    def head(self, name: str) -> Head | None:
        return next((h for h in self.heads if h.name == name), None)

    async def run(self, path: Path | None = None, install_signals: bool = True) -> None:
        """Serve the socket and render until stop(). install_signals=False when the
        caller handles SIGINT/SIGTERM itself (with the notch, the main thread is
        AppKit's and this loop runs on another thread, where asyncio can't take signals)."""
        path = path or socket_path()
        claim_socket(path)
        server = await asyncio.start_unix_server(self._handle, path=str(path))
        os.chmod(path, 0o600)
        if install_signals:
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, self.stop)
        for head in self.heads:
            await head.reset()
        self.source = version.source_version()
        self._check_installed()
        log.info("%s", version.describe(__version__, self.source))
        log.info("listening on %s; showing on %s", path, ", ".join(h.name for h in self.heads))
        plugin_task = asyncio.ensure_future(self._run_plugin())
        count_task = asyncio.ensure_future(self._count_tokens())
        try:
            async with server:
                await self._render_loop()
        finally:
            plugin_task.cancel()
            count_task.cancel()
            for head in self.heads:
                await head.reset()
            path.unlink(missing_ok=True)

    def _tokens_plugin_on(self) -> bool:
        cfg = self.cfg.plugin
        return cfg.enabled and not cfg.command and cfg.builtin == "tokens"

    async def _update_usage(self) -> usage.UsageSummary:
        """Count today's tokens (Claude Code's new transcript lines, plus OpenCode's running
        count) and keep the result for the dropdown. In a thread: the first count of the day
        walks every Claude Code transcript."""
        if self._claude_tokens is None:
            self._claude_tokens = usage.TokenCounter()
        await asyncio.to_thread(self._claude_tokens.update)
        summary = usage.UsageSummary(self._claude_tokens.tokens, self.opencode_tokens.tokens())
        if summary != self.usage:
            self.usage = summary
            self._wake.set()
        return summary

    async def _count_tokens(self) -> None:
        """Keep self.usage current for the notch's dropdown when the tokens
        built-in isn't already counting (it calls _update_usage itself, so they never
        count twice)."""
        if self.head("notch") is None:
            return
        if self._tokens_plugin_on():
            return
        while not self._stop.is_set():
            try:
                await self._update_usage()
            except Exception:  # a bad transcript must never stop the daemon
                log.exception("counting tokens failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self.cfg.plugin.interval_s)

    async def _run_plugin(self) -> None:
        """Keep the plugin area's drawing up to date for the render loop.

        With no command configured this is a built-in: the clock (redrawn as each minute
        starts) or today's token count (every interval_s). A command replaces it and runs
        every interval_s. On failure (exit status,
        timeout, unusable output) the area shows an amber "!" and the error is logged and
        reported by `agentbar status`.
        """
        cfg = self.cfg.plugin
        width = layout.region_x(self.cfg.layout)
        if not cfg.enabled:
            return
        if width < 1:
            if self.head("notch") is None:
                log.warning("plugin disabled: the tiles leave no columns on the left ([layout] x)")
                return
            width = PLUGIN_TEXT_WIDTH  # only the notch's dropdown shows it
        name = cfg.command or f"built-in {cfg.builtin}"
        tokens = self._tokens_plugin_on()
        log.info("plugin: %s in a %dx%d area", name, width, plugin.HEIGHT)
        while not self._stop.is_set():
            started = time.time()
            notch_text = None  # optional: a plugin may give the notch a short text; only tokens does
            try:
                if cfg.command:
                    output = await self._plugin_output(cfg.command, cfg.timeout_s)
                elif tokens:
                    total = (await self._update_usage()).all.total
                    output = plugin.tokens_output(total, width)
                    notch_text = plugin.tokens_notch(total)
                else:
                    output = plugin.clock_output(datetime.now(), width)
                elements = plugin.parse(output, width)
                error = None
            except (plugin.PluginError, OSError) as exc:
                elements, error, notch_text = plugin.error_mark(width), str(exc), None
            except Exception as exc:  # untrusted output must never stop the loop
                log.exception("plugin output handling failed")
                elements, error, notch_text = plugin.error_mark(width), f"internal error: {exc}", None
            if error != (self.plugin_status or {}).get("error"):
                if error:
                    log.warning("plugin failed: %s", error)
                else:
                    log.info("plugin ok")
            self.plugin_status = {"command": name, "last_run": started, "error": error}
            self._plugin_elements = {e["id"]: e for e in elements}
            self._plugin_notch = notch_text
            self._wake.set()
            # The clock wakes just after the minute turns; the others run every interval_s.
            clock = datetime.now()
            on_the_minute = not cfg.command and cfg.builtin == "clock"
            wait = 60.05 - clock.second - clock.microsecond / 1e6 if on_the_minute else cfg.interval_s
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), wait)

    @staticmethod
    async def _plugin_output(command: str, timeout_s: float) -> str:
        proc = await asyncio.create_subprocess_exec(
            "/bin/sh",
            "-c",
            command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,  # its own process group, so a timeout kills its children too
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout_s)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
            raise plugin.PluginError(f"timed out after {timeout_s:g} s") from None
        if proc.returncode != 0:
            detail = err.decode(errors="replace").strip().splitlines()
            raise plugin.PluginError(f"exit status {proc.returncode}" + (f": {detail[-1][:200]}" if detail else ""))
        return out.decode(errors="replace")

    async def _run_demo(self, msg: dict, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Play demo scenes in place of the real sessions, streaming captions to the client.

        Real events keep updating self.registry meanwhile; its tiles come back when the
        demo ends or the client disconnects (Ctrl-C).
        """

        def reply(obj: dict) -> None:
            writer.write(json.dumps(obj).encode() + b"\n")

        scenes = list(msg.get("scenes") or demo.SCENES)
        unknown = [s for s in scenes if s not in demo.SCENES]
        if self._demo is not None or unknown:
            reply({"error": "a demo is already running" if self._demo is not None else f"unknown scene: {unknown[0]}"})
            await writer.drain()
            return
        t = self.cfg.timing
        self._demo = Registry(t.done_decay_s, t.session_ttl_s, is_alive=lambda _: True, agent_pulse_s=t.agent_pulse_s)
        started = time.monotonic()

        async def on_step(scene: str, step: demo.Step) -> None:
            self._wake.set()
            if step.caption:
                reply({"t": round(time.monotonic() - started, 1), "scene": scene, "caption": step.caption})
                await writer.drain()

        player = asyncio.ensure_future(
            demo.play(
                self._demo,
                scenes,
                loop=bool(msg.get("loop")),
                on_step=on_step,
                time_scale=float(msg.get("time_scale") or 1.0),
            )
        )
        client_gone = asyncio.ensure_future(reader.read())  # EOF once the client goes away
        log.info("demo started: %s%s", ", ".join(scenes), " (loop)" if msg.get("loop") else "")
        try:
            await asyncio.wait({player, client_gone}, return_when=asyncio.FIRST_COMPLETED)
            if player.done() and player.exception() is None:
                reply({"done": True})
                await writer.drain()
        finally:
            player.cancel()
            client_gone.cancel()
            self._demo = None
            self._wake.set()
            log.info("demo ended")

    def status(self) -> dict:
        return {
            "version": __version__,
            "source": self.source,
            "warnings": list(self.warnings),
            "demo": self._demo is not None,
            "plugin": self.plugin_status,
            "heads": {h.name: h.status() for h in self.heads},
            "sessions": [
                {
                    "source": s.source,
                    "session_id": s.session_id,
                    "cwd": s.cwd,
                    "title": s.title,
                    "state": s.state.name,
                    "state_since": s.state_since,
                    "pid": s.pid,
                    "detail": s.detail,
                    "active": s.active,
                    "agents": [
                        {"agent_id": a.agent_id, "agent_type": a.agent_type, "state": a.state.name}
                        for a in s.agents.values()
                    ],
                }
                for s in self.registry.sessions()
            ],
        }

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=1.0)
            msg = json.loads(line)
            if msg.get("type") == "status":
                writer.write(json.dumps(self.status()).encode() + b"\n")
                await writer.drain()
                return
            if msg.get("type") == "clear":
                reply = {"cleared": self.clear_inactive(), "after_s": self.cfg.timing.inactive_after_s}
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
                return
            if msg.get("type") == "demo":
                await self._run_demo(msg, reader, writer)
                return
            if msg.get("type") == "screen":
                bar = self.head("busybar")
                rgb = await bar.screen() if bar is not None else None
                reply = {"rgb": base64.b64encode(rgb).decode() if rgb else None}
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
                return
            if self._recent.seen(msg.get("event_id")):
                return
            if msg.get("type") == "usage":
                self._count_usage(msg)
                return
            ev = adapters.normalize(
                str(msg.get("source", "")),
                msg.get("payload") or {},
                float(msg.get("ts") or time.time()),
                msg.get("pid"),
            )
            if ev is not None:
                known = self.registry.get(ev.source, ev.session_id) is not None
                changed = self.registry.apply(ev)
                if ev.source == opencode.SOURCE:
                    changed = self._opencode_name(ev, known) or changed
                if changed:
                    self._wake.set()
        except (TimeoutError, ValueError, TypeError, AttributeError, ConnectionError) as exc:
            log.debug("dropped message: %s", exc)
        finally:
            writer.close()

    def clear_inactive(self) -> list[dict]:
        """Remove sessions with nothing going on for [timing] inactive_after_s (`agentbar
        clear`, and the notch's "Clear" item, through the daemon's loop)."""
        gone = self.registry.clear_inactive(time.time(), self.cfg.timing.inactive_after_s)
        if gone:
            self._wake.set()
        return [{"source": s.source, "session_id": s.session_id, "cwd": s.cwd, "title": s.title} for s in gone]

    def _clearable(self, now: float) -> int:
        after = self.cfg.timing.inactive_after_s
        return sum(1 for s in self.registry.sessions() if s.active and inactive(s, now, after))

    def _check_installed(self) -> None:
        """Warn when the OpenCode plugin or the skill was installed by another agentbar
        version: they're copies, so only `agentbar install` updates them."""
        try:
            found = tuple(install.stale_parts())
        except OSError as exc:
            log.debug("couldn't check the installed plugin and skill: %s", exc)
            return
        if found != self.warnings:
            for warning in found:
                log.warning("%s", warning)
            self.warnings = found
            self._wake.set()

    def _opencode_name(self, ev, known: bool) -> bool:
        """Keep the names you give OpenCode sessions across daemon restarts (names.py):
        save the name the registry kept after a rename (OpenCode's own auto-titles never
        get that far), restore it the first time a session is heard from, and forget it
        when the session ends. Returns True if a restored name changed the session."""
        if ev.agent_id is not None:
            return False
        if ev.kind is EventKind.END:
            self.names.forget(ev.session_id)
            return False
        session = self.registry.get(ev.source, ev.session_id)
        if session is None:
            return False
        if ev.renamed is not None:
            self.names.set(ev.session_id, session.title)
            return False
        title = self.names.get(ev.session_id) if not known and session.title is None else None
        if title is None:
            return False
        log.info("session %s: restored the name %r", ev.session_id, title)
        session.title = title
        return True

    def _count_usage(self, msg: dict) -> None:
        """A model step's tokens, from the OpenCode plugin."""
        tokens = msg.get("tokens")
        if isinstance(tokens, (int, float)) and not isinstance(tokens, bool) and tokens > 0:
            self.opencode_tokens.add(int(tokens), float(msg.get("ts") or time.time()), msg.get("kinds"))

    async def _render_loop(self) -> None:
        runners = [HeadRunner(head) for head in self.heads]
        tasks = [asyncio.ensure_future(runner.run()) for runner in runners]
        try:
            await self._render_frames(runners)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _render_frames(self, runners: list[HeadRunner]) -> None:
        timing = self.cfg.timing
        half = timing.blink_period_s / 2
        step = timing.shimmer_step_s
        next_refresh = time.monotonic() + timing.refresh_s
        while not self._stop.is_set():
            self._wake.clear()
            now = time.time()
            self.registry.tick(now)  # real sessions keep updating while a demo plays
            if self._demo is not None:
                self._demo.tick(now)
            sessions = (self._demo if self._demo is not None else self.registry).sessions()
            mono = time.monotonic()
            if mono >= next_refresh:
                self._check_installed()
                for head in self.heads:
                    head.invalidate()
                next_refresh = mono + timing.refresh_s
            # One frame clock: every animation steps on multiples of its period counted
            # from the same origin, so changes that fall on the same instant go out in
            # one draw request, and the notch blinks in step with the bar.
            bar = self.head("busybar")
            frame = Frame(
                sessions=sessions,
                now=now,
                blink_on=int(mono / half) % 2 == 0,
                shimmer_phase=int(mono / step),  # frame count; layout takes each animation's cycle
                plugin_elements=self._plugin_elements,
                plugin_status=self.plugin_status,
                bar=bar.status() if bar is not None else None,
                demo=self._demo is not None,
                plugin_notch=self._plugin_notch,
                usage=self.usage,
                mono=mono,
                warnings=self.warnings,
                clearable=0 if self._demo is not None else self._clearable(now),
            )
            for runner in runners:
                runner.offer(frame)
            periods = [p for head in self.heads for p in head.periods(sessions)]
            timeout = min([next_boundary(mono, p) for p in periods], default=1.0)
            await self._sleep(timeout)

    async def _sleep(self, timeout: float) -> None:
        waiters = {asyncio.ensure_future(self._wake.wait()), asyncio.ensure_future(self._stop.wait())}
        _, pending = await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
