"""Which agentbar is running: the installed version, and for an editable install the
checkout it runs from.

An editable install keeps the version it was installed with, while its code follows
whatever the checkout has now (a pull, another branch). So for one, `git describe`
of the checkout says what's really running; a wheel install has no checkout.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import __version__

PACKAGE_DIR = Path(__file__).resolve().parent


def source_version(package_dir: Path = PACKAGE_DIR) -> str | None:
    """`git describe --tags --dirty --always` of the checkout this package runs from,
    such as v0.2.0-3-gabc1234-dirty, or None when it isn't running from a checkout."""
    try:
        top = subprocess.run(
            ["git", "-C", str(package_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if top.returncode != 0 or (Path(top.stdout.strip()) / "src" / "agentbar").resolve() != package_dir:
            return None  # not this repository's own src/agentbar (say, a venv inside some other repo)
        out = subprocess.run(
            ["git", "-C", str(package_dir), "describe", "--tags", "--dirty", "--always"],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def describe(version: str = __version__, source: str | None = None) -> str:
    """One line: "agentbar 0.2.0", or "agentbar 0.2.0 (checkout v0.2.0-3-gabc1234)"."""
    return f"agentbar {version}" + (f" (checkout {source})" if source else "")


RESTART = "launchctl kickstart -k gui/$(id -u)/com.agentbar.daemon"


def status_lines(daemon: str | None, daemon_source: str | None, here: str, here_source: str | None) -> list[str]:
    """`agentbar status`'s version lines: what the daemon runs, and a warning when this
    command is newer code than it (reinstalled, or the checkout moved since it started)."""
    if daemon is None:
        return [f"daemon: version unknown (started before 0.2.0); restart it: {RESTART}"]
    lines = [f"daemon: {describe(daemon, daemon_source)}"]
    moved = daemon_source is not None and here_source is not None and daemon_source != here_source
    if daemon != here or moved:
        lines.append(f"  this command is {describe(here, here_source)}; restart the daemon to run it: {RESTART}")
    return lines
