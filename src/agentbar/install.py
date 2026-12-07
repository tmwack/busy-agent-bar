"""Install/uninstall the harness integrations (Claude Code hooks, the OpenCode plugin),
the agentbar-icon skill, and the launchd agent."""

from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
from importlib import resources
from pathlib import Path

from . import __version__

MARKER = "agentbar-hook"
CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"
# OpenCode loads every .ts file in its global plugins directory.
OPENCODE_PLUGINS = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode" / "plugins"
OPENCODE_PLUGIN_FILE = "agentbar.ts"
OPENCODE_MARKER = "agentbar-opencode-plugin"
# Skills: OpenCode also reads ~/.claude/skills, so one copy there serves both harnesses;
# without Claude Code it goes in OpenCode's own folder. Never both: same id, two copies.
CLAUDE_SKILLS = Path.home() / ".claude" / "skills"
OPENCODE_SKILLS = OPENCODE_PLUGINS.parent / "skills"
SKILLS = ("agentbar-icon",)
SKILL_MARKER = "agentbar-skill"
HARNESSES = ("claude", "opencode")
LAUNCHD_LABEL = "com.agentbar.daemon"
LAUNCHD_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
LOG_PATH = Path.home() / "Library" / "Logs" / "agentbar.log"

# event -> (matcher or None, resolve the harness PID on this event)
CLAUDE_EVENTS: dict[str, tuple[str | None, bool]] = {
    "SessionStart": (None, True),
    "UserPromptSubmit": (None, True),
    "PreToolUse": ("*", False),
    "PostToolUse": ("*", False),
    "PostToolUseFailure": ("*", False),
    "PermissionRequest": ("*", False),
    "Notification": (None, False),
    "Stop": (None, False),
    "SessionEnd": (None, False),
    "SubagentStart": (None, False),
    "SubagentStop": (None, False),
}
HOOK_TIMEOUT_S = 5


def executable(name: str) -> Path:
    """Sibling of the running interpreter's scripts (uv tool / venv), else PATH."""
    candidate = Path(sys.executable).parent / name
    if candidate.exists():
        return candidate
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"cannot find {name}; is agentbar installed?")
    return Path(found)


def _strip_ours(hooks: dict) -> dict:
    cleaned: dict = {}
    for event, groups in hooks.items():
        kept_groups = []
        for group in groups:
            inner = [h for h in group.get("hooks", []) if MARKER not in str(h.get("command", ""))]
            if inner:
                kept_groups.append({**group, "hooks": inner})
        if kept_groups:
            cleaned[event] = kept_groups
    return cleaned


def merge_hooks(settings: dict, hook_exe: Path) -> dict:
    hooks = _strip_ours(settings.get("hooks", {}))
    for event, (matcher, resolve_pid) in CLAUDE_EVENTS.items():
        command = f"{shlex.quote(str(hook_exe))} claude-code" + (" --resolve-pid" if resolve_pid else "")
        group: dict = {"hooks": [{"type": "command", "command": command, "timeout": HOOK_TIMEOUT_S}]}
        if matcher is not None:
            group = {"matcher": matcher, **group}
        hooks.setdefault(event, []).append(group)
    return {**settings, "hooks": hooks}


def remove_hooks(settings: dict) -> dict:
    hooks = _strip_ours(settings.get("hooks", {}))
    out = {k: v for k, v in settings.items() if k != "hooks"}
    if hooks:
        out["hooks"] = hooks
    return out


def _rewrite(path: Path, transform) -> Path | None:
    settings = json.loads(path.read_text()) if path.exists() else {}
    backup = None
    if path.exists():
        backup = path.with_name(f"{path.name}.agentbar-backup-{int(time.time())}")
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(transform(settings), indent=2) + "\n")
    os.replace(tmp, path)
    return backup


def install_hooks(settings_path: Path = CLAUDE_SETTINGS) -> Path | None:
    hook_exe = executable("agentbar-hook")
    return _rewrite(settings_path, lambda s: merge_hooks(s, hook_exe))


def uninstall_hooks(settings_path: Path = CLAUDE_SETTINGS) -> Path | None:
    if not settings_path.exists():
        return None
    return _rewrite(settings_path, remove_hooks)


def detect_harnesses() -> list[str]:
    """The harnesses installed here: Claude Code if ~/.claude exists, OpenCode if its
    command is on PATH or its config directory exists."""
    found = []
    if CLAUDE_SETTINGS.parent.exists():
        found.append("claude")
    if shutil.which("opencode") or OPENCODE_PLUGINS.parent.exists():
        found.append("opencode")
    return found


def opencode_plugin_source() -> str:
    return resources.files("agentbar").joinpath("opencode_plugin.ts").read_text()


def stamp(text: str, marker: str, version: str = __version__) -> str:
    """The copied file's marker comment, with the agentbar version that installed it:
    "agentbar-opencode-plugin: installed by" -> "agentbar-opencode-plugin 0.2.4: installed by"."""
    return text.replace(f"{marker}:", f"{marker} {version}:", 1)


def stamped_version(text: str, marker: str) -> str | None:
    """The version in a copied file's marker, or None if it has none (installed before 0.2.4)."""
    match = re.search(rf"{re.escape(marker)}(?: (\S+))?:", text)
    return match.group(1) if match else None


def stale_parts(
    version: str = __version__,
    plugins_dir: Path = OPENCODE_PLUGINS,
    skill_roots: tuple[Path, ...] = (CLAUDE_SKILLS, OPENCODE_SKILLS),
) -> list[str]:
    """Warnings for installed copies from another agentbar version: the OpenCode plugin
    and the skills are copies, so updating agentbar doesn't update them;
    `agentbar install` does. Parts that aren't installed are left out."""
    found = []
    plugin = plugins_dir / OPENCODE_PLUGIN_FILE
    if plugin.is_file():
        text = plugin.read_text(errors="replace")
        if OPENCODE_MARKER in text:
            found.append(("the OpenCode plugin", stamped_version(text, OPENCODE_MARKER)))
    for root in skill_roots:
        for name in SKILLS:
            entry = root / name / "SKILL.md"
            if _ours(root / name):
                found.append((f"the {name} skill", stamped_version(entry.read_text(errors="replace"), SKILL_MARKER)))
    return [
        f"{what} is from {f'agentbar {was}' if was else 'an older agentbar'}, agentbar is {version}: "
        "run agentbar install"
        for what, was in found
        if was != version
    ]


def install_opencode_plugin(plugins_dir: Path = OPENCODE_PLUGINS) -> Path:
    """Write the plugin into OpenCode's global plugins directory (replacing an older
    copy of ours). OpenCode picks it up without a restart."""
    target = plugins_dir / OPENCODE_PLUGIN_FILE
    if target.exists() and OPENCODE_MARKER not in target.read_text(errors="replace"):
        raise SystemExit(f"{target} exists and isn't agentbar's plugin; move it away first")
    plugins_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(stamp(opencode_plugin_source(), OPENCODE_MARKER))
    os.replace(tmp, target)
    return target


def uninstall_opencode_plugin(plugins_dir: Path = OPENCODE_PLUGINS) -> Path | None:
    """Remove our plugin file; returns its path if there was one."""
    target = plugins_dir / OPENCODE_PLUGIN_FILE
    if not target.exists() or OPENCODE_MARKER not in target.read_text(errors="replace"):
        return None
    target.unlink()
    return target


def _ours(skill_dir: Path) -> bool:
    entry = skill_dir / "SKILL.md"
    return entry.is_file() and SKILL_MARKER in entry.read_text(errors="replace")


def install_skills(root: Path) -> list[Path]:
    """Copy agentbar's skills into a skills folder (replacing older copies of ours).
    Refuses to overwrite a skill of the same name that isn't agentbar's."""
    installed = []
    for name in SKILLS:
        target = root / name
        if target.exists() and not _ours(target):
            raise SystemExit(f"{target} exists and isn't agentbar's skill; move it away first")
        source = resources.files("agentbar").joinpath("skills", name)
        tmp = root / f".{name}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for item in source.iterdir():
            if item.name == "SKILL.md":
                (tmp / item.name).write_text(stamp(item.read_text(), SKILL_MARKER))
            elif item.is_file():
                (tmp / item.name).write_bytes(item.read_bytes())
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
        installed.append(target)
    return installed


def uninstall_skills(root: Path) -> list[Path]:
    """Remove agentbar's skills from a skills folder; returns those removed."""
    removed = []
    for name in SKILLS:
        target = root / name
        if _ours(target):
            shutil.rmtree(target)
            removed.append(target)
    return removed


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install_agent() -> None:
    LAUNCHD_PLIST.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [str(executable("agentbar")), "run"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(LOG_PATH),
        "StandardErrorPath": str(LOG_PATH),
    }
    LAUNCHD_PLIST.write_bytes(plistlib.dumps(plist))
    reload_agent()


UNLOAD_WAIT_S = 10.0  # how long to wait for the old agent to unload
BOOTSTRAP_TRIES = 5


def reload_agent(sleep=time.sleep, step_s: float = 0.2) -> None:
    """Unload the agent if it's loaded, wait until it's gone, and load it from the plist.

    `bootout` returns before launchd has finished removing the service, and a
    `bootstrap` in that gap fails with "5: Input/output error" (seen installing 0.2.0
    over a running daemon, 2026-12-06). So wait for `print` to stop finding it, and
    retry the bootstrap a few times in case launchd is still settling.
    """
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LAUNCHD_LABEL}"
    if _launchctl("print", target).returncode == 0:
        _launchctl("bootout", target)
        waited = 0.0
        while _launchctl("print", target).returncode == 0:
            if waited >= UNLOAD_WAIT_S:
                raise SystemExit(f"{LAUNCHD_LABEL} didn't unload within {UNLOAD_WAIT_S:g} s; try again")
            sleep(step_s)
            waited += step_s
    for attempt in range(BOOTSTRAP_TRIES):
        result = _launchctl("bootstrap", domain, str(LAUNCHD_PLIST))
        if result.returncode == 0:
            return
        if attempt + 1 < BOOTSTRAP_TRIES:
            sleep(0.5)
    raise SystemExit(f"launchctl bootstrap failed: {result.stderr.strip()}")


def restart_agent() -> bool:
    """Restart the launchd agent so it rereads its config. False if it isn't loaded."""
    target = f"gui/{os.getuid()}/{LAUNCHD_LABEL}"
    if _launchctl("print", target).returncode != 0:
        return False
    return _launchctl("kickstart", "-k", target).returncode == 0


def uninstall_agent() -> None:
    _launchctl("bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL}")
    LAUNCHD_PLIST.unlink(missing_ok=True)
