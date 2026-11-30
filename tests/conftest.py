import pytest


@pytest.fixture(autouse=True)
def private_state_dir(tmp_path, monkeypatch):
    """Keep tests off the real ~/.local/state/agentbar (e.g. the OpenCode token total)."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
