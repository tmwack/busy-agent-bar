import importlib.util
import re
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("release", Path(__file__).parent.parent / "scripts" / "release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

CHANGELOG = """# Changelog

## [Unreleased]

## [0.2.0] - 2026-12-06

### Added

- Things.

## [0.1.0] - 2026-10-29

- First.

[0.2.0]: https://example.com/compare/v0.1.0...v0.2.0
"""


class FakeGit:
    """Answers the commands release.py runs, and records them."""

    def __init__(self, dist, **overrides):
        self.dist = dist
        self.calls = []
        self.answers = {
            "git branch --show-current": "main\n",
            "git status --porcelain": "",
            "git rev-parse HEAD": "abc\n",
            "git rev-parse origin/main": "abc\n",
            "git tag --list v0.2.0": "",
            "git ls-remote --tags origin v0.2.0": "",
            **overrides,
        }
        self.wheel_version = "0.2.0"

    def __call__(self, cmd):
        key = " ".join(cmd)
        self.calls.append(key)
        if cmd[:2] == ["uv", "build"]:
            (self.dist / f"agentbar-{self.wheel_version}-py3-none-any.whl").write_text("wheel")
        return self.answers.get(key, "")


def test_notes_are_the_versions_section():
    assert release.changelog_notes(CHANGELOG, "0.2.0") == "### Added\n\n- Things.\n"
    assert release.changelog_notes(CHANGELOG, "0.1.0") == "- First.\n"  # stops at the link definitions
    with pytest.raises(release.ReleaseError, match="no dated section"):
        release.changelog_notes(CHANGELOG, "0.3.0")
    with pytest.raises(release.ReleaseError, match="no dated section"):
        release.changelog_notes("## [0.3.0] - 2026-12-07\n\n## [0.2.0] - 2026-12-06\n- x\n", "0.3.0")  # empty


@pytest.mark.parametrize(
    ("version", "overrides", "message"),
    [
        ("v0.2", {}, "isn't a version"),
        ("0.2.0", {"git branch --show-current": "feature\n"}, "release from main"),
        ("0.2.0", {"git status --porcelain": " M README.md\n"}, "uncommitted changes"),
        ("0.2.0", {"git rev-parse origin/main": "def\n"}, "isn't the same as origin/main"),
        ("0.2.0", {"git tag --list v0.2.0": "v0.2.0\n"}, "already exists"),
        ("0.2.0", {"git ls-remote --tags origin v0.2.0": "abc refs/tags/v0.2.0\n"}, "already exists"),
    ],
)
def test_checks_refuse_before_anything_happens(tmp_path, version, overrides, message):
    git = FakeGit(tmp_path, **overrides)
    with pytest.raises(release.ReleaseError, match=message):
        release.release(version, git, CHANGELOG, tmp_path)
    assert not any(c.startswith(("git tag -a", "git push", "gh ", "uv ")) for c in git.calls)


def test_a_release_tags_builds_then_pushes_and_publishes(tmp_path):
    git = FakeGit(tmp_path)
    assert release.release("0.2.0", git, CHANGELOG, tmp_path) == "released v0.2.0: agentbar-0.2.0-py3-none-any.whl"
    acts = [c for c in git.calls if c.startswith(("git tag -a", "uv build", "git push", "gh release"))]
    assert acts == [
        "git tag -a v0.2.0 -m agentbar 0.2.0",
        f"uv build --wheel --out-dir {tmp_path}",
        "git push origin v0.2.0",
        f"gh release create v0.2.0 {tmp_path / 'agentbar-0.2.0-py3-none-any.whl'} --title agentbar 0.2.0 "
        f"--notes-file {tmp_path / 'notes.md'}",
    ]
    assert (tmp_path / "notes.md").read_text() == "### Added\n\n- Things.\n"


def test_a_wrong_wheel_version_removes_the_tag_and_pushes_nothing(tmp_path):
    git = FakeGit(tmp_path)
    git.wheel_version = "0.1.dev40+gabc"  # hatch-vcs didn't see the tag
    with pytest.raises(release.ReleaseError, match=re.escape("expected agentbar-0.2.0-py3-none-any.whl")):
        release.release("0.2.0", git, CHANGELOG, tmp_path)
    assert "git tag -d v0.2.0" in git.calls
    assert not any(c.startswith(("git push", "gh ")) for c in git.calls)


def test_a_dry_run_only_checks(tmp_path):
    git = FakeGit(tmp_path)
    assert release.release("0.2.0", git, CHANGELOG, tmp_path, dry_run=True).startswith("dry run: v0.2.0")
    assert not any(c.startswith(("git tag -a", "uv ", "git push", "gh ")) for c in git.calls)
