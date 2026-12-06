"""Cut an agentbar release: scripts/release.py 0.2.0 [--dry-run]

Checks first, then acts, and builds before it pushes anything:

1. Checks: on main, up to date with origin/main, a clean tree, no v<version> tag here
   or on origin, and a "## [<version>] - <date>" section with notes in CHANGELOG.md.
2. Tags v<version> (annotated) and builds the wheel; hatch-vcs takes the version from
   that tag, and the wheel's name must say <version>.
3. Pushes the tag and creates the GitHub release with the wheel and the changelog
   section as its notes.

If anything fails before the push, the local tag is deleted again. --dry-run stops
after the checks. Stdlib only; needs git, uv and gh (signed in).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r"^\d+\.\d+\.\d+$")

Run = Callable[[list[str]], str]


class ReleaseError(Exception):
    pass


def run_command(cmd: list[str]) -> str:
    """Run a command in the repository; its stdout, or ReleaseError with its stderr."""
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise ReleaseError(f"{' '.join(cmd)} failed: {(out.stderr or out.stdout).strip()}")
    return out.stdout


def changelog_notes(changelog: str, version: str) -> str:
    """The body of the "## [<version>] - <date>" section, without its heading."""
    match = re.search(
        rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)",
        changelog,
        re.M | re.S,
    )
    if not match or not match.group(1).strip():
        raise ReleaseError(f"CHANGELOG.md has no dated section with notes for {version} (## [{version}] - YYYY-MM-DD)")
    return match.group(1).strip() + "\n"


def check(version: str, run: Run, changelog: str) -> str:
    """Everything that must hold before tagging; returns the release notes."""
    if not VERSION.match(version):
        raise ReleaseError(f"{version!r} isn't a version like 0.2.0")
    tag = f"v{version}"
    if run(["git", "branch", "--show-current"]).strip() != "main":
        raise ReleaseError("release from main")
    if run(["git", "status", "--porcelain"]).strip():
        raise ReleaseError("the working tree has uncommitted changes")
    run(["git", "fetch", "--tags", "origin"])
    if run(["git", "rev-parse", "HEAD"]).strip() != run(["git", "rev-parse", "origin/main"]).strip():
        raise ReleaseError("main isn't the same as origin/main; pull or push first")
    if run(["git", "tag", "--list", tag]).strip() or run(["git", "ls-remote", "--tags", "origin", tag]).strip():
        raise ReleaseError(f"{tag} already exists")
    return changelog_notes(changelog, version)


def release(version: str, run: Run, changelog: str, dist: Path, dry_run: bool = False) -> str:
    notes = check(version, run, changelog)
    tag = f"v{version}"
    if dry_run:
        return f"dry run: {tag} would be released with these notes:\n\n{notes}"
    run(["git", "tag", "-a", tag, "-m", f"agentbar {version}"])
    try:
        run(["uv", "build", "--wheel", "--out-dir", str(dist)])
        wheel = dist / f"agentbar-{version}-py3-none-any.whl"
        if not wheel.exists():
            built = ", ".join(p.name for p in dist.glob("*.whl")) or "nothing"
            raise ReleaseError(f"expected {wheel.name}, but the build made {built}")
    except ReleaseError:
        run(["git", "tag", "-d", tag])  # nothing was pushed: leave no trace
        raise
    run(["git", "push", "origin", tag])
    notes_file = dist / "notes.md"
    notes_file.write_text(notes)
    run(["gh", "release", "create", tag, str(wheel), "--title", f"agentbar {version}", "--notes-file", str(notes_file)])
    return f"released {tag}: {wheel.name}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cut an agentbar release")
    parser.add_argument("version", help="such as 0.2.0")
    parser.add_argument("--dry-run", action="store_true", help="only run the checks")
    args = parser.parse_args(argv)
    changelog = (ROOT / "CHANGELOG.md").read_text()
    try:
        with tempfile.TemporaryDirectory(prefix="agentbar-release-") as dist:
            print(release(args.version, run_command, changelog, Path(dist), args.dry_run))
    except ReleaseError as exc:
        print(f"release: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
