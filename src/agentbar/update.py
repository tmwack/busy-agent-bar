"""`agentbar update`: install the newest release, then refresh what `agentbar install` copies.

1. Ask GitHub for the releases (public, no sign-in) and pick the newest, or the one
   asked for with --version.
2. Show the notes of every release between the installed one and it, and say so loudly
   if any has a Breaking section (see CHANGELOG.md).
3. `uv tool install --reinstall <its wheel>`.
4. Run the *new* `agentbar install` (this process still holds the old code), which
   refreshes the Claude Code hooks, the OpenCode plugin and the skill, and reloads the
   launchd agent.

An editable install (a clone, for development) is refused: it updates with `git pull`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .version import source_version

REPO = "tmwack/busy-agent-bar"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

Fetch = Callable[[str], object]
Run = Callable[[list[str]], int]


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class Release:
    version: str  # 0.2.6
    wheel_url: str
    notes: str

    @property
    def key(self) -> tuple[int, int, int]:
        return parse(self.version)

    @property
    def breaking(self) -> bool:
        return bool(re.search(r"^### Breaking", self.notes, re.M))


def parse(version: str) -> tuple[int, int, int]:
    match = VERSION.match(version.strip())
    if not match:
        raise UpdateError(f"{version!r} isn't a release version like 0.2.6")
    return int(match[1]), int(match[2]), int(match[3])


def fetch_json(url: str) -> object:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "agentbar"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except OSError as exc:
        raise UpdateError(f"couldn't reach GitHub: {exc}") from None


def releases(fetch: Fetch = fetch_json) -> list[Release]:
    """Published releases that have a wheel, newest first."""
    out = []
    for item in fetch(RELEASES_URL) or []:
        if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
            continue
        tag = str(item.get("tag_name", ""))
        if not VERSION.match(tag):
            continue
        version = tag.lstrip("v")
        wheel = next(
            (a.get("browser_download_url") for a in item.get("assets") or [] if a.get("name", "").endswith(".whl")),
            None,
        )
        if wheel:
            out.append(Release(version, wheel, str(item.get("body") or "").strip()))
    return sorted(out, key=lambda r: r.key, reverse=True)


def plan(installed: str, available: list[Release], wanted: str | None = None) -> tuple[Release | None, list[Release]]:
    """The release to install (None if already up to date) and the releases it brings in,
    oldest first. An explicit --version is installed even if it's the same or older."""
    if not available:
        raise UpdateError(f"no releases with a wheel at github.com/{REPO}")
    if wanted is not None:
        target = next((r for r in available if r.key == parse(wanted)), None)
        if target is None:
            raise UpdateError(f"there's no release {wanted}; newest is {available[0].version}")
    else:
        target = available[0]
    try:
        current = parse(installed)
    except UpdateError:
        current = (0, 0, 0)  # an unreleased build: everything is newer
    newer = sorted((r for r in available if current < r.key <= target.key), key=lambda r: r.key)
    if wanted is None and target.key <= current:
        return None, []
    return target, newer


def run_command(cmd: list[str]) -> int:
    return subprocess.run(cmd).returncode


def update(
    check: bool = False,
    wanted: str | None = None,
    installed: str = __version__,
    editable: str | None = None,
    fetch: Fetch = fetch_json,
    run: Run = run_command,
    uv: str | None = None,
    agentbar: Path | None = None,
    out: Callable[[str], None] = print,
) -> int:
    if editable is not None:
        raise UpdateError(
            f"this agentbar runs from a clone ({editable}); update it with git pull, "
            "then uv tool install --editable . --reinstall and agentbar install"
        )
    target, brings = plan(installed, releases(fetch), wanted)
    if target is None:
        out(f"agentbar {installed} is the newest release")
        return 0
    out(f"agentbar {installed} -> {target.version}")
    for release in brings:
        out(f"\n## {release.version}\n\n{release.notes or '(no notes)'}")
    if any(r.breaking for r in brings):
        out("\n⚠ This update has breaking changes (see Breaking above): check your config after it.")
    if check:
        out(f"\nrun agentbar update to install {target.version}")
        return 0
    uv = uv or shutil.which("uv")
    if uv is None:
        raise UpdateError("can't find uv; install it (brew install uv) and try again")
    out(f"\ninstalling {target.wheel_url}")
    if run([uv, "tool", "install", "--reinstall", target.wheel_url]) != 0:
        raise UpdateError("uv tool install failed; agentbar is unchanged")
    # The new agentbar, not this process: it holds the old code and would install old copies.
    agentbar = agentbar or Path(sys.executable).parent / "agentbar"
    if run([str(agentbar), "install"]) != 0:
        raise UpdateError(f"agentbar {target.version} is installed, but agentbar install failed; run it again")
    out(f"\nagentbar {target.version} is installed and running")
    return 0


def main(check: bool, wanted: str | None) -> int:
    try:
        return update(check=check, wanted=wanted, editable=source_version())
    except UpdateError as exc:
        print(f"agentbar update: {exc}", file=sys.stderr)
        return 1
