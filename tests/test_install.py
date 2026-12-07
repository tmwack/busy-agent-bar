from pathlib import Path

import pytest

from agentbar import install
from agentbar.install import (
    CLAUDE_EVENTS,
    OPENCODE_MARKER,
    OPENCODE_PLUGIN_FILE,
    install_opencode_plugin,
    merge_hooks,
    opencode_plugin_source,
    remove_hooks,
    uninstall_opencode_plugin,
)

OTHER = {"type": "command", "command": "afplay ding.aiff"}


def test_merge_is_idempotent_and_preserves_other_hooks():
    settings = {"model": "opus", "hooks": {"Stop": [{"hooks": [OTHER]}]}}
    once = merge_hooks(settings, Path("/bin/agentbar-hook"))
    twice = merge_hooks(once, Path("/bin/agentbar-hook"))
    assert once == twice
    assert set(CLAUDE_EVENTS) <= set(twice["hooks"])
    assert {"SubagentStart", "SubagentStop"} <= set(twice["hooks"])
    assert twice["hooks"]["Stop"][0]["hooks"] == [OTHER]
    assert twice["model"] == "opus"
    pre = twice["hooks"]["PreToolUse"][0]
    assert pre["matcher"] == "*" and "--resolve-pid" not in pre["hooks"][0]["command"]
    assert "--resolve-pid" in twice["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]


def test_remove_leaves_only_other_hooks():
    merged = merge_hooks({"hooks": {"Stop": [{"hooks": [OTHER]}]}}, Path("/bin/agentbar-hook"))
    assert remove_hooks(merged) == {"hooks": {"Stop": [{"hooks": [OTHER]}]}}
    assert remove_hooks(merge_hooks({}, Path("/bin/agentbar-hook"))) == {}


def test_opencode_plugin_install_is_idempotent_and_removable(tmp_path):
    plugins = tmp_path / "opencode" / "plugins"
    target = install_opencode_plugin(plugins)
    assert target == plugins / OPENCODE_PLUGIN_FILE
    assert install_opencode_plugin(plugins) == target
    assert target.read_text() == install.stamp(opencode_plugin_source(), OPENCODE_MARKER)
    assert OPENCODE_MARKER in target.read_text()
    assert sorted(p.name for p in plugins.iterdir()) == [OPENCODE_PLUGIN_FILE]
    assert uninstall_opencode_plugin(plugins) == target
    assert not target.exists()
    assert uninstall_opencode_plugin(plugins) is None


def test_opencode_plugin_leaves_other_files_alone(tmp_path):
    other = tmp_path / OPENCODE_PLUGIN_FILE
    other.write_text("export default {}\n")
    with pytest.raises(SystemExit):
        install_opencode_plugin(tmp_path)
    assert uninstall_opencode_plugin(tmp_path) is None
    assert other.read_text() == "export default {}\n"


def test_skills_install_replace_and_uninstall(tmp_path):
    from agentbar.install import SKILL_MARKER, install_skills, uninstall_skills

    root = tmp_path / "skills"
    (target,) = install_skills(root)
    assert target == root / "agentbar-icon"
    body = (target / "SKILL.md").read_text()
    assert body.startswith("---\nname: agentbar icon\ndescription: ") and SKILL_MARKER in body
    assert install_skills(root) == [target]  # replaces our own copy
    assert sorted(p.name for p in root.iterdir()) == ["agentbar-icon"]  # no temp dir left
    assert uninstall_skills(root) == [target] and not target.exists()
    assert uninstall_skills(root) == []


def test_skills_leave_a_skill_of_the_same_name_alone(tmp_path):
    from agentbar.install import install_skills, uninstall_skills

    theirs = tmp_path / "agentbar-icon"
    theirs.mkdir()
    (theirs / "SKILL.md").write_text("---\nname: mine\n---\n")
    with pytest.raises(SystemExit):
        install_skills(tmp_path)
    assert uninstall_skills(tmp_path) == []
    assert (theirs / "SKILL.md").read_text() == "---\nname: mine\n---\n"


def test_install_puts_one_copy_of_the_skill_where_both_harnesses_find_it(tmp_path, monkeypatch):
    from agentbar import cli, install

    monkeypatch.setattr(install, "install_opencode_plugin", lambda d: d / "agentbar.ts")
    claude = tmp_path / "home" / ".claude" / "skills"
    opencode = tmp_path / "opencode" / "skills"
    args = ["--claude-skills", str(claude), "--opencode-skills", str(opencode), "--no-agent"]

    # OpenCode only, no Claude Code here: OpenCode's own folder.
    assert cli.main(["install", "--harness", "opencode", *args]) == 0
    assert (opencode / "agentbar-icon").is_dir() and not claude.exists()
    # Claude Code arrives: the copy moves to ~/.claude/skills, which OpenCode reads too.
    claude.parent.mkdir(parents=True)
    assert cli.main(["install", "--harness", "opencode", *args]) == 0
    assert (claude / "agentbar-icon").is_dir() and not (opencode / "agentbar-icon").exists()
    # Uninstalling one harness keeps it for the other; uninstalling both removes it.
    monkeypatch.setattr(install, "uninstall_opencode_plugin", lambda d: None)
    monkeypatch.setattr(install, "uninstall_hooks", lambda p: None)
    assert cli.main(["uninstall", "--harness", "opencode", *args]) == 0
    assert (claude / "agentbar-icon").is_dir()
    assert cli.main(["uninstall", *args]) == 0
    assert not (claude / "agentbar-icon").exists()


class FakeLaunchd:
    """launchctl as seen right after a bootout: the service lingers for a few prints,
    and a bootstrap while it does fails with error 5."""

    def __init__(self, loaded=True, linger=3, bootstrap_failures=0):
        self.loaded, self.linger, self.bootstrap_failures = loaded, linger, bootstrap_failures
        self.calls = []

    def __call__(self, *args):
        import subprocess

        self.calls.append(args[0])
        code, err = 0, ""
        if args[0] == "print":
            if self.loaded and self.linger == 0 and "bootout" in self.calls:
                self.loaded = False
            if "bootout" in self.calls and self.linger:
                self.linger -= 1
            code = 0 if self.loaded else 113
        elif args[0] == "bootout":
            pass
        elif args[0] == "bootstrap":
            if self.loaded or self.bootstrap_failures:
                self.bootstrap_failures = max(self.bootstrap_failures - 1, 0)
                code, err = 5, "Bootstrap failed: 5: Input/output error"
            else:
                self.loaded = True
        return subprocess.CompletedProcess(["launchctl", *args], code, "", err)


def test_reload_waits_for_the_old_agent_to_unload(monkeypatch):
    from agentbar import install

    launchd = FakeLaunchd(loaded=True, linger=3)
    monkeypatch.setattr(install, "_launchctl", launchd)
    install.reload_agent(sleep=lambda s: None)
    assert launchd.loaded
    assert launchd.calls[:2] == ["print", "bootout"] and launchd.calls.count("bootstrap") == 1


def test_reload_retries_a_bootstrap_that_fails_while_launchd_settles(monkeypatch):
    from agentbar import install

    launchd = FakeLaunchd(loaded=False, bootstrap_failures=2)
    monkeypatch.setattr(install, "_launchctl", launchd)
    install.reload_agent(sleep=lambda s: None)
    assert launchd.loaded and launchd.calls.count("bootstrap") == 3 and "bootout" not in launchd.calls


def test_reload_gives_up_with_launchds_message(monkeypatch):
    from agentbar import install

    launchd = FakeLaunchd(loaded=False, bootstrap_failures=99)
    monkeypatch.setattr(install, "_launchctl", launchd)
    with pytest.raises(SystemExit, match="5: Input/output error"):
        install.reload_agent(sleep=lambda s: None)
    assert launchd.calls.count("bootstrap") == install.BOOTSTRAP_TRIES


def test_installed_copies_are_stamped_with_the_version(tmp_path):
    from agentbar import __version__

    plugin = install.install_opencode_plugin(tmp_path / "plugins")
    assert install.stamped_version(plugin.read_text(), install.OPENCODE_MARKER) == __version__
    (skill,) = install.install_skills(tmp_path / "skills")
    assert install.stamped_version((skill / "SKILL.md").read_text(), install.SKILL_MARKER) == __version__
    assert install._ours(skill)  # the stamp keeps the marker the installer looks for
    assert install.stamped_version("// agentbar-opencode-plugin: installed by", install.OPENCODE_MARKER) is None


def test_stale_parts_warns_about_copies_from_another_version(tmp_path):
    plugins, claude, opencode = tmp_path / "plugins", tmp_path / "claude", tmp_path / "opencode"
    roots = (claude, opencode)
    assert install.stale_parts("0.2.4", plugins, roots) == []  # nothing installed: nothing to warn about
    install.install_opencode_plugin(plugins)
    install.install_skills(claude)
    plugin = plugins / install.OPENCODE_PLUGIN_FILE
    plugin.write_text(install.stamp(install.opencode_plugin_source(), install.OPENCODE_MARKER, "0.2.3"))
    skill = claude / "agentbar-icon" / "SKILL.md"
    skill.write_text("<!-- agentbar-skill: installed by agentbar install -->\n")  # as 0.2.3 wrote it: no stamp
    assert install.stale_parts("0.2.4", plugins, roots) == [
        "the OpenCode plugin is from agentbar 0.2.3, agentbar is 0.2.4: run agentbar install",
        "the agentbar-icon skill is from an older agentbar, agentbar is 0.2.4: run agentbar install",
    ]
    install.install_opencode_plugin(plugins)
    install.install_skills(claude)
    from agentbar import __version__

    assert install.stale_parts(__version__, plugins, roots) == []  # agentbar install fixes it
