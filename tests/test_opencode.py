from agentbar.adapters import normalize
from agentbar.model import AgentState, EventKind
from agentbar.registry import Registry


def ev(name, ts=1.0, **extra):
    payload = {"event": name, "session_id": "ses_root", "origin_id": "ses_root", "cwd": "/w/proj", **extra}
    return normalize("opencode", payload, ts, None)


def sub(name, origin="ses_child", ts=1.0, **extra):
    return ev(name, ts=ts, agent_id="ses_child", origin_id=origin, agent_type="explore", **extra)


def test_state_mapping():
    assert ev("session.created").state is AgentState.IDLE
    assert ev("session.execution.started").state is AgentState.WORKING
    assert ev("session.tool.called", tool="bash").state is AgentState.WORKING
    assert ev("session.step.ended").state is AgentState.WORKING
    assert ev("permission.asked", action="bash").state is AgentState.NEEDS_INPUT
    assert ev("form.created").state is AgentState.NEEDS_INPUT
    assert ev("permission.replied").state is AgentState.WORKING
    assert ev("form.replied").state is AgentState.WORKING
    assert ev("form.cancelled").state is AgentState.WORKING
    assert ev("session.execution.succeeded").state is AgentState.DONE
    assert ev("session.execution.failed").state is AgentState.DONE
    assert ev("session.execution.interrupted", reason="user").state is AgentState.DONE
    assert ev("session.deleted").kind is EventKind.END
    assert ev("session.archived").kind is EventKind.END


def test_details():
    assert ev("session.tool.called", tool="bash").detail == "bash"
    assert ev("permission.asked", action="edit").detail == "edit"
    assert ev("form.created").detail == "question"


def test_superseded_interrupt_and_unknown_events_touch():
    assert ev("session.execution.interrupted", reason="superseded").kind is EventKind.TOUCH
    assert ev("session.renamed").kind is EventKind.TOUCH


def test_never_sets_title_or_pid():
    e = ev("session.execution.started", title="Auto generated title")
    assert e.title is None and e.pid is None and e.cwd == "/w/proj"


def test_rejects_incomplete():
    assert normalize("opencode", {"event": "session.execution.started"}, 1.0, None) is None
    assert normalize("opencode", {"session_id": "s"}, 1.0, None) is None


def test_subagent_events_carry_agent():
    start = sub("session.execution.started")
    assert (start.kind, start.state, start.session_id, start.agent_id, start.agent_type) == (
        EventKind.STATE,
        AgentState.WORKING,
        "ses_root",
        "ses_child",
        "explore",
    )
    assert sub("permission.asked").state is AgentState.NEEDS_INPUT
    assert sub("session.created").kind is EventKind.TOUCH
    assert sub("session.execution.succeeded").kind is EventKind.END
    assert sub("session.deleted").kind is EventKind.END


def test_only_the_subagents_own_session_ends_its_square():
    assert sub("session.execution.started", origin="ses_grandchild").state is AgentState.WORKING
    assert sub("session.execution.succeeded", origin="ses_grandchild").kind is EventKind.TOUCH
    assert sub("session.deleted", origin="ses_grandchild").kind is EventKind.TOUCH


def test_session_lifecycle_in_registry():
    r = Registry(done_decay_s=3600, session_ttl_s=7200)
    r.apply(ev("session.created", ts=1))
    (s,) = r.sessions()
    assert not s.active and s.pid is None
    r.apply(ev("session.execution.started", ts=2))
    r.apply(sub("session.execution.started", ts=3))
    r.apply(sub("permission.asked", ts=4))
    assert s.active and s.state is AgentState.WORKING and s.top_state is AgentState.NEEDS_INPUT
    r.apply(sub("session.execution.succeeded", ts=5))
    r.apply(ev("session.execution.succeeded", ts=6))
    assert s.state is AgentState.DONE and s.top_state is AgentState.DONE
    r.apply(ev("session.deleted", ts=7))
    assert r.sessions() == []


def test_renames_and_auto_title_marks():
    renamed = ev("session.renamed", title="Payments refactor")
    assert (renamed.kind, renamed.renamed, renamed.title, renamed.title_pending) == (
        EventKind.TOUCH,
        "Payments refactor",
        None,
        False,
    )
    assert ev("session.title.generating").title_pending
    # A subagent's title never labels a tile; a rename without a title is ignored.
    assert sub("session.renamed", title="explore the repo").renamed is None
    assert sub("session.title.generating").title_pending is False
    assert ev("session.renamed").renamed is None


def test_only_your_own_rename_labels_the_tile():
    r = Registry(done_decay_s=3600, session_ttl_s=7200)
    r.apply(ev("session.created", ts=1))
    (s,) = r.sessions()
    # OpenCode's auto-title: announced by the plugin's title hook, then the rename.
    r.apply(ev("session.title.generating", ts=2))
    assert not r.apply(ev("session.renamed", ts=5, title="Reply with word OK"))
    assert s.title is None
    # Your rename, later.
    assert r.apply(ev("session.renamed", ts=60, title="  Payments  "))
    assert s.title == "Payments"
    assert not r.apply(ev("session.renamed", ts=61, title="Payments"))  # unchanged
    # OpenCode retitling later is still ignored, and keeps your title.
    r.apply(ev("session.title.generating", ts=100))
    r.apply(ev("session.renamed", ts=104, title="Something else"))
    assert s.title == "Payments"


def test_a_stale_auto_title_mark_does_not_swallow_your_rename():
    r = Registry(done_decay_s=3600, session_ttl_s=7200)
    r.apply(ev("session.title.generating", ts=1))  # a generation that never finished
    r.apply(ev("session.renamed", ts=1 + 301, title="Mine"))
    (s,) = r.sessions()
    assert s.title == "Mine" and s.auto_title_until is None
    assert r.apply(ev("session.renamed", ts=400, title=""))  # cleared: back to the folder
    assert s.title is None


def test_a_moved_session_takes_its_new_folders_icon():
    from agentbar.config import LayoutConfig
    from agentbar.layout import icon_for

    r = Registry(done_decay_s=3600, session_ttl_s=7200)
    r.apply(ev("session.execution.started", ts=1, cwd="/Users/me"))
    moved = ev("session.moved", ts=2, cwd="/Users/me/src/delivery")
    assert moved.kind is EventKind.TOUCH and moved.cwd == "/Users/me/src/delivery"
    assert r.apply(moved)  # visible change: the folder, so the label and icon
    (s,) = r.sessions()
    assert s.cwd == "/Users/me/src/delivery" and s.state is AgentState.WORKING  # state untouched
    cfg = LayoutConfig(icons={"/Users/me/src/delivery": ("#",)})
    assert icon_for(s, cfg) == ("#",)
