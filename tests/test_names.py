import json

from agentbar.names import MAX_AGE_S, RememberedNames


def test_names_persist_and_can_be_cleared(tmp_path):
    path = tmp_path / "opencode-names.json"
    names = RememberedNames(path, now=lambda: 1000.0)
    names.set("ses_1", "📰 e-ink dashboard")
    names.set("ses_2", "Payments")
    again = RememberedNames(path, now=lambda: 2000.0)
    assert again.get("ses_1") == "📰 e-ink dashboard" and again.get("ses_2") == "Payments"
    again.set("ses_2", None)  # cleared
    again.forget("ses_1")  # deleted
    assert RememberedNames(path, now=lambda: 2000.0).get("ses_1") is None
    assert json.loads(path.read_text()) == {}


def test_old_names_and_a_bad_file_are_dropped(tmp_path):
    path = tmp_path / "opencode-names.json"
    RememberedNames(path, now=lambda: 0.0).set("ses_old", "Old")
    RememberedNames(path, now=lambda: 10.0).set("ses_new", "New")
    later = RememberedNames(path, now=lambda: MAX_AGE_S + 5.0)
    assert later.get("ses_old") is None and later.get("ses_new") == "New"
    path.write_text("not json")
    assert RememberedNames(path).get("ses_new") is None
