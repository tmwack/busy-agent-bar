import agentbar
from agentbar import version
from agentbar.config import Config
from agentbar.daemon import Daemon


def test_status_lines_say_what_the_daemon_runs():
    assert version.status_lines("0.2.0", None, "0.2.0", None) == ["daemon: agentbar 0.2.0"]
    assert version.status_lines("0.2.0", "v0.2.0", "0.2.0", "v0.2.0") == ["daemon: agentbar 0.2.0 (checkout v0.2.0)"]


def test_status_lines_warn_when_this_command_is_newer_code():
    reinstalled = version.status_lines("0.2.0", None, "0.3.0", None)
    assert reinstalled[0] == "daemon: agentbar 0.2.0"
    assert "this command is agentbar 0.3.0; restart the daemon" in reinstalled[1]
    moved = version.status_lines("0.2.0", "v0.2.0", "0.2.0", "v0.2.0-2-gabc1234")  # an editable checkout moved on
    assert "this command is agentbar 0.2.0 (checkout v0.2.0-2-gabc1234)" in moved[1]
    assert version.RESTART in moved[1]
    old = version.status_lines(None, None, "0.2.0", None)  # a daemon from before versions were reported
    assert old == [f"daemon: version unknown (started before 0.2.0); restart it: {version.RESTART}"]


def test_source_version_is_none_outside_a_checkout(tmp_path):
    assert version.source_version(tmp_path) is None


def test_the_daemon_reports_its_version():
    class Head:
        name = "busybar"

        def status(self):
            return {"blocked": False, "reachable": True}

    status = Daemon(Config(), [Head()]).status()
    assert status["version"] == agentbar.__version__ and "source" in status


def test_clear_command_says_what_it_cleared(monkeypatch, capsys):
    from agentbar import cli

    monkeypatch.setattr(cli, "_ask", lambda kind: {"cleared": [], "after_s": 300})
    assert cli.main(["clear"]) == 0
    assert "nothing to clear" in capsys.readouterr().out
    cleared = [{"source": "opencode", "session_id": "ses_abcdef123", "cwd": "/w/p", "title": "🐝 agentbar"}]
    monkeypatch.setattr(cli, "_ask", lambda kind: {"cleared": cleared, "after_s": 300})
    assert cli.main(["clear"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("cleared 1 inactive session;") and '"🐝 agentbar" /w/p  (opencode ses_abcd)' in out
