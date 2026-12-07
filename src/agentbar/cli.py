"""agentbar CLI: run | status | screen | demo | install | uninstall."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import socket
import sys
import time
from pathlib import Path

from . import __version__, demo, icons, install, version
from .config import HEADS
from .paths import config_path, socket_path


def _run(args: argparse.Namespace) -> int:
    from .config import check_heads, load
    from .daemon import Daemon
    from .heads import BusyBarHead
    from .sink import BusyBarSink, LogSink

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not args.verbose:
        # busylib and its HTTP client each log every request at INFO.
        for name in ("busylib", "httpx", "httpx2"):
            logging.getLogger(name).setLevel(logging.WARNING)
    cfg = load(args.config)
    if args.head:
        try:
            cfg.output.heads = check_heads(args.head)
        except ValueError as exc:
            print(f"agentbar: {exc}", file=sys.stderr)
            return 2
    heads, ui = [], None
    for name in cfg.output.heads:
        if name == "busybar":
            sink = LogSink() if args.dry_run else BusyBarSink(cfg.busybar, cfg.timing.busy_retry_s)
            heads.append(BusyBarHead(cfg, sink))
        elif name == "notch":
            from .notch import NotchHead
            from .notch_app import NotchApp  # AppKit: only imported with the notch head on

            ui = NotchApp(cfg.notch)
            heads.append(NotchHead(cfg, ui.publish, ui.status))
    daemon = Daemon(cfg, heads)
    if ui is not None:
        from .notch_app import run

        run(daemon, ui)  # AppKit on this thread, the daemon on another
    else:
        asyncio.run(daemon.run())
    return 0


def _ask(kind: str) -> dict | None:
    """Send one request to the daemon and return its reply."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(str(socket_path()))
            sock.sendall(json.dumps({"v": 1, "type": kind}).encode() + b"\n")
            return json.loads(sock.makefile("rb").readline())
    except OSError as exc:
        print(f"daemon not reachable at {socket_path()}: {exc}", file=sys.stderr)
        return None


def pixel_symbol(r: int, g: int, b: int) -> str:
    """Rough colour of one framebuffer pixel, as a terminal block."""
    if max(r, g, b) < 24:
        return "⬛"
    if r > 2 * b and g > 2 * b and r >= g:
        return "🟨" if r > 128 else "🟫"  # amber; dim amber is the blink's off phase
    if g > 2 * r and g >= b:
        return "🟩" if g >= 150 else "🟢"  # green, dim green
    if b > r and b >= g:
        return "🟦"  # cyan / steel blue
    return "⬜"


def _screen(args: argparse.Namespace) -> int:
    for i in range(args.frames):
        reply = _ask("screen")
        if reply is None:
            return 1
        if not reply.get("rgb"):
            print("no capture (bar unreachable or not in [output] heads, or --dry-run)", file=sys.stderr)
            return 1
        rgb = base64.b64decode(reply["rgb"])
        if args.frames > 1:
            print(f"capture {i + 1}")
        for y in range(16):
            print("".join(pixel_symbol(*rgb[(y * 72 + x) * 3 : (y * 72 + x) * 3 + 3]) for x in range(72)))
        if i + 1 < args.frames:
            time.sleep(args.interval)
    return 0


def _demo(args: argparse.Namespace) -> int:
    scenes = args.scene or list(demo.SCENES)
    request = {"v": 1, "type": "demo", "scenes": scenes, "loop": args.loop}
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(str(socket_path()))
    except OSError as exc:
        print(f"daemon not reachable at {socket_path()}: {exc}", file=sys.stderr)
        return 1
    length = f"{demo.duration(scenes):.0f} s" + (", looping" if args.loop else "")
    print(f"demo: {', '.join(scenes)} ({length}); Ctrl-C stops it and restores the bar")
    scene = None
    with sock:
        sock.sendall(json.dumps(request).encode() + b"\n")
        try:
            for line in sock.makefile("rb"):
                reply = json.loads(line)
                if "error" in reply:
                    print(f"demo: {reply['error']}", file=sys.stderr)
                    return 1
                if reply.get("done"):
                    print("demo finished, bar restored")
                    return 0
                if reply["scene"] != scene:
                    scene = reply["scene"]
                    print(f"-- {scene}")
                minutes, seconds = divmod(int(reply["t"]), 60)
                print(f"[{minutes}:{seconds:02}] {reply['caption']}")
        except KeyboardInterrupt:
            print("\ndemo stopped, bar restored")
            return 0
    print("daemon closed the connection", file=sys.stderr)
    return 1


def _clear(_: argparse.Namespace) -> int:
    reply = _ask("clear")
    if reply is None:
        return 1
    cleared = reply.get("cleared", [])
    if not cleared:
        minutes = round(float(reply.get("after_s", 300)) / 60, 1)
        print(
            f"nothing to clear: no done or idle session has been quiet for {minutes:g} min ([timing] inactive_after_s)"
        )
        return 0
    print(f"cleared {len(cleared)} inactive session{'s' if len(cleared) > 1 else ''}; each comes back when it's used:")
    for s in cleared:
        where = s.get("cwd") or "-"
        if s.get("title"):
            where = f'"{s["title"]}" {where}'
        print(f"  {where}  ({s['source']} {s['session_id'][:8]})")
    return 0


def _status(_: argparse.Namespace) -> int:
    status = _ask("status")
    if status is None:
        return 1
    for line in version.status_lines(
        status.get("version"), status.get("source"), __version__, version.source_version()
    ):
        print(line)
    for warning in install.stale_parts():  # checked here too, so it shows without a daemon restart
        print(f"⚠ {warning}")
    heads = status.get("heads", {})
    if bar := heads.get("busybar"):
        print(f"bar: {'unreachable' if not bar['reachable'] else 'yielding to BUSY' if bar['blocked'] else 'ok'}")
    else:
        print("bar: not in use ([output] heads)")
    if "notch" in heads:
        display = heads["notch"].get("display")
        print(f"notch: on {display}" if display else "notch: on, but no display has a notch (hidden)")
    if status.get("demo"):
        print("demo: running (real sessions are hidden until it ends)")
    if plug := status.get("plugin"):
        ago = int(time.time() - plug["last_run"])
        state = f"error: {plug['error']}" if plug["error"] else "ok"
        print(f"plugin: {plug['command']}  ({state}, ran {ago}s ago)")
    now = time.time()
    for s in status["sessions"]:
        age = int(now - s["state_since"])
        where = s["cwd"] or "-"
        if s.get("title"):
            where = f'"{s["title"]}" {where}'
        hidden = "" if s.get("active", True) else "  [hidden until its first prompt]"
        print(f"{s['state']:<12} {age:>5}s  {where}  ({s['source']} {s['session_id'][:8]} pid={s['pid']}){hidden}")
        for a in s.get("agents", []):
            print(f"  └ {a['state']:<12} {a['agent_type'] or 'agent'} {a['agent_id'][:12]}")
    if not status["sessions"]:
        print("no sessions")
    return 0


def _update(args: argparse.Namespace) -> int:
    from . import update

    return update.main(args.check, args.wanted)


def _install(args: argparse.Namespace) -> int:
    harnesses = args.harness or install.detect_harnesses()
    if not harnesses:
        print("found neither Claude Code (~/.claude) nor OpenCode; pass --harness claude|opencode", file=sys.stderr)
        return 1
    if "claude" in harnesses:
        backup = install.install_hooks(args.settings)
        print(f"Claude Code hooks installed in {args.settings}" + (f" (backup: {backup})" if backup else ""))
    if "opencode" in harnesses:
        target = install.install_opencode_plugin(args.opencode_plugins)
        print(f"OpenCode plugin installed at {target}")
    # One copy of the skills: ~/.claude/skills serves Claude Code and OpenCode alike, so
    # it goes there whenever Claude Code is on this machine, even with --harness opencode.
    claude_here = "claude" in harnesses or args.claude_skills.parent.exists()
    root, other = (
        (args.claude_skills, args.opencode_skills) if claude_here else (args.opencode_skills, args.claude_skills)
    )
    install.uninstall_skills(other)
    for target in install.install_skills(root):
        print(f"skill installed at {target}")
    if not args.no_agent:
        install.install_agent()
        print(f"launchd agent loaded ({install.LAUNCHD_LABEL}); log: {install.LOG_PATH}")
    return 0


def _uninstall(args: argparse.Namespace) -> int:
    harnesses = args.harness or list(install.HARNESSES)
    if "claude" in harnesses:
        backup = install.uninstall_hooks(args.settings)
        print(f"Claude Code hooks removed from {args.settings}" + (f" (backup: {backup})" if backup else ""))
    if "opencode" in harnesses:
        removed = install.uninstall_opencode_plugin(args.opencode_plugins)
        print(f"OpenCode plugin removed from {removed}" if removed else "no OpenCode plugin to remove")
    if set(harnesses) == set(install.HARNESSES):  # one harness's uninstall leaves the skill for the other
        for target in install.uninstall_skills(args.claude_skills) + install.uninstall_skills(args.opencode_skills):
            print(f"skill removed from {target}")
    if not args.no_agent:
        install.uninstall_agent()
        print("launchd agent removed")
    return 0


def _read_mask(source: str | None) -> str:
    """A mask from a file, or from stdin for "-" or no file."""
    if source in (None, "-"):
        if sys.stdin.isatty():
            print("paste the icon (rows of # and .), then Ctrl-D:", file=sys.stderr)
        return sys.stdin.read()
    return Path(source).read_text()


def _restart(args: argparse.Namespace, what: str) -> None:
    if args.no_restart:
        print(f"restart the daemon to show {what}: launchctl kickstart -k gui/$(id -u)/{install.LAUNCHD_LABEL}")
    elif install.restart_agent():
        print(f"daemon restarted; {what} shows now")
    else:
        print(f"the launchd agent isn't loaded; restart your daemon to show {what}")


def _icon(args: argparse.Namespace) -> int:
    path = args.config or config_path()
    try:
        if args.icon_cmd == "preview":
            print(icons.preview(icons.mask(_read_mask(args.file))))
        elif args.icon_cmd == "list":
            found = icons.projects(path)
            if not found:
                print(f"no project icons or emoji in {path}")
            for folder, (rows, symbol) in found.items():
                print(folder + (f"   emoji {symbol}" if symbol else ""))
                if rows is not None:
                    print(icons.preview(rows))
        elif args.icon_cmd == "set":
            # An --emoji alone leaves the icon as it is; give a file (or -) to set both.
            want_icon = args.file is not None or args.emoji is None
            rows = icons.mask(_read_mask(args.file)) if want_icon else None
            symbol = icons.emoji(args.emoji) if args.emoji is not None else None
            text = path.read_text() if path.exists() else ""
            backup = icons.write_config(path, icons.set_project(text, args.folder, rows, symbol))
            if rows is not None:
                print(icons.preview(rows))
            what = " and ".join(w for w, v in (("icon", rows), (f"emoji {symbol}", symbol)) if v is not None)
            saved = f"{what} for {icons.folder_key(args.folder)} saved in {path}"
            print(saved + (f" (backup: {backup})" if backup else ""))
            _restart(args, "it")
        elif args.icon_cmd == "remove":
            icon, emoji = (not args.emoji, not args.icon) if args.icon or args.emoji else (True, True)
            text = path.read_text() if path.exists() else ""
            backup = icons.write_config(path, icons.remove_project(text, args.folder, icon=icon, emoji=emoji))
            what = "icon and emoji" if icon and emoji else ("icon" if icon else "emoji")
            print(f"{what} for {icons.folder_key(args.folder)} removed from {path} (backup: {backup})")
            _restart(args, "the label again")
    except (ValueError, OSError) as exc:  # IconError is a ValueError, as are config errors
        print(f"agentbar icon: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentbar")
    parser.add_argument("--version", action="version", version=version.describe(__version__, version.source_version()))
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the daemon in the foreground")
    run.add_argument("--dry-run", action="store_true", help="log renders instead of drawing")
    run.add_argument("--config", type=Path, default=None)
    run.add_argument(
        "--head",
        action="append",
        choices=list(HEADS),
        help="where to show sessions (repeatable; default: [output] heads in the config)",
    )
    run.add_argument("-v", "--verbose", action="store_true")
    run.set_defaults(fn=_run)

    sub.add_parser("status", help="show sessions tracked by the daemon").set_defaults(fn=_status)
    sub.add_parser(
        "clear", help="remove done or idle sessions quiet for 5 minutes from the bar and notch"
    ).set_defaults(fn=_clear)

    up = sub.add_parser("update", help="install the newest release, then refresh the plugin, skill and daemon")
    up.add_argument("--check", action="store_true", help="only say whether there's a newer release, with its notes")
    up.add_argument("--version", dest="wanted", metavar="X.Y.Z", help="install this release (also to go back)")
    up.set_defaults(fn=lambda args: _update(args))

    screen = sub.add_parser("screen", help="capture the bar's front display through the daemon")
    screen.add_argument("--frames", type=int, default=1, help="number of captures")
    screen.add_argument("--interval", type=float, default=1.0, help="seconds between captures")
    screen.set_defaults(fn=_screen)

    play = sub.add_parser("demo", help="play a scripted demo on the bar; real sessions return afterwards")
    play.add_argument(
        "--scene",
        action="append",
        choices=list(demo.SCENES),
        help="scene to play (repeatable; default: all, in order)",
    )
    play.add_argument("--loop", action="store_true", help="repeat until Ctrl-C")
    play.set_defaults(fn=_demo)

    icon = sub.add_parser("icon", help="preview, set, list or remove project icons and emoji (agentbar-icon skill)")
    icon.add_argument("--config", type=Path, default=None, help="config file (default: ~/.config/agentbar/config.toml)")
    icon_sub = icon.add_subparsers(dest="icon_cmd", required=True)
    mask_help = "file with the icon's rows of # and . (default or -: stdin)"
    p = icon_sub.add_parser("preview", help="check an icon and show it on a tile")
    p.add_argument("file", nargs="?", help=mask_help)
    p = icon_sub.add_parser("set", help="give a project folder (and the folders below it) an icon and/or emoji")
    p.add_argument("folder")
    p.add_argument("file", nargs="?", help=mask_help + "; with --emoji alone, the icon is left as it is")
    p.add_argument("--emoji", help="an emoji for the notch, in place of the initials")
    p.add_argument("--no-restart", action="store_true", help="don't restart the daemon")
    icon_sub.add_parser("list", help="show the configured icons and emoji")
    p = icon_sub.add_parser("remove", help="remove a folder's icon and emoji (or just one)")
    p.add_argument("folder")
    only = p.add_mutually_exclusive_group()
    only.add_argument("--icon", action="store_true", help="remove only the icon")
    only.add_argument("--emoji", action="store_true", help="remove only the emoji")
    p.add_argument("--no-restart", action="store_true", help="don't restart the daemon")
    icon.set_defaults(fn=_icon)

    for name, fn, text, which in (
        ("install", _install, "add the harness integrations and the launchd agent", "default: those found here"),
        ("uninstall", _uninstall, "remove the harness integrations and the launchd agent", "default: both"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument(
            "--harness",
            action="append",
            choices=install.HARNESSES,
            help=f"Claude Code hooks or the OpenCode plugin (repeatable; {which})",
        )
        p.add_argument("--settings", type=Path, default=install.CLAUDE_SETTINGS, help="Claude Code settings file")
        p.add_argument("--opencode-plugins", type=Path, default=install.OPENCODE_PLUGINS, help="OpenCode plugins dir")
        p.add_argument("--claude-skills", type=Path, default=install.CLAUDE_SKILLS, help="Claude Code skills dir")
        p.add_argument("--opencode-skills", type=Path, default=install.OPENCODE_SKILLS, help="OpenCode skills dir")
        p.add_argument("--no-agent", action="store_true", help="integrations only; skip launchd")
        p.set_defaults(fn=fn)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
