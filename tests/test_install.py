from pathlib import Path

import pytest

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
    assert target.read_text() == opencode_plugin_source()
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
