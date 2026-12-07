from pathlib import Path

import pytest

from agentbar import update


def gh(*versions, breaking=()):
    """A GitHub releases list, newest first, as the API returns it."""
    return [
        {
            "tag_name": f"v{v}",
            "draft": False,
            "prerelease": False,
            "body": ("### Breaking\n\n- Gone.\n" if v in breaking else "") + f"### Fixed\n\n- In {v}.",
            "assets": [{"name": f"agentbar-{v}-py3-none-any.whl", "browser_download_url": f"https://x/{v}.whl"}],
        }
        for v in versions
    ]


def run_update(fetched, **kw):
    lines, calls = [], []
    code = update.update(
        fetch=lambda url: fetched,
        run=lambda cmd: calls.append(cmd) or 0,
        uv="/bin/uv",
        agentbar=Path("/tools/agentbar/bin/agentbar"),
        out=lines.append,
        **kw,
    )
    return code, "\n".join(lines), calls


def test_releases_skip_drafts_prereleases_odd_tags_and_wheelless_ones():
    items = [
        *gh("0.2.5"),
        {**gh("0.3.0")[0], "draft": True},
        {**gh("0.2.9")[0], "prerelease": True},
        {**gh("0.2.8")[0], "tag_name": "nightly"},
        {**gh("0.2.7")[0], "assets": []},
        *gh("0.2.10"),
    ]
    assert [r.version for r in update.releases(lambda url: items)] == ["0.2.10", "0.2.5"]  # numeric, not text order


def test_up_to_date_does_nothing():
    code, out, calls = run_update(gh("0.2.5", "0.2.4"), installed="0.2.5")
    assert code == 0 and out == "agentbar 0.2.5 is the newest release" and calls == []


def test_update_shows_every_new_releases_notes_then_installs_the_new_wheel_and_runs_the_new_install():
    code, out, calls = run_update(gh("0.2.7", "0.2.6", "0.2.5"), installed="0.2.5")
    assert code == 0
    assert out.index("## 0.2.6") < out.index("## 0.2.7") and "## 0.2.5" not in out
    assert "breaking" not in out.lower()
    assert calls == [
        ["/bin/uv", "tool", "install", "--reinstall", "https://x/0.2.7.whl"],
        ["/tools/agentbar/bin/agentbar", "install"],
    ]


def test_breaking_changes_are_called_out():
    _, out, _ = run_update(gh("0.3.0", "0.2.5", breaking=("0.3.0",)), installed="0.2.5", check=True)
    assert "⚠ This update has breaking changes" in out


def test_check_only_reports():
    code, out, calls = run_update(gh("0.2.6", "0.2.5"), installed="0.2.5", check=True)
    assert code == 0 and calls == [] and out.endswith("run agentbar update to install 0.2.6")


def test_an_explicit_version_installs_even_the_same_or_an_older_one():
    _, _, calls = run_update(gh("0.2.6", "0.2.5"), installed="0.2.6", wanted="0.2.5")
    assert calls[0][-1] == "https://x/0.2.5.whl"
    with pytest.raises(update.UpdateError, match=r"no release 9\.9\.9; newest is 0\.2\.6"):
        run_update(gh("0.2.6"), installed="0.2.6", wanted="9.9.9")


def test_an_editable_install_is_refused():
    with pytest.raises(update.UpdateError, match="runs from a clone"):
        run_update(gh("0.2.6"), installed="0.2.5", editable="v0.2.5-3-gabc")


def test_a_failed_uv_install_stops_before_agentbar_install():
    calls = []
    with pytest.raises(update.UpdateError, match="agentbar is unchanged"):
        update.update(
            fetch=lambda url: gh("0.2.6"),
            run=lambda cmd: calls.append(cmd) or 1,
            uv="/bin/uv",
            installed="0.2.5",
            out=lambda s: None,
        )
    assert len(calls) == 1


def test_an_unreleased_build_counts_as_older_than_any_release():
    target, brings = update.plan("0.2.6.dev3+gabc", update.releases(lambda url: gh("0.2.6", "0.2.5")))
    assert target.version == "0.2.6" and [r.version for r in brings] == ["0.2.5", "0.2.6"]
