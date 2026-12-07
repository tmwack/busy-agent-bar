import json
import os
from datetime import date, datetime, timedelta

from agentbar.usage import OpenCodeTokens, TokenCounter, Tokens, UsageSummary, compact, opencode_kinds

TODAY = date(2026, 11, 23)


def at(day, hour=12):
    """An ISO UTC timestamp, as Claude Code writes them, for a local time on `day`."""
    local = datetime(day.year, day.month, day.day, hour).astimezone()
    return local.astimezone().isoformat().replace("+00:00", "Z")


def assistant(message_id, day=TODAY, inp=10, out=5, cache_write=100, cache_read=1000, entrypoint=None):
    usage = {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": cache_write,
        "cache_read_input_tokens": cache_read,
    }
    entry = {"type": "assistant", "timestamp": at(day), "message": {"id": message_id, "usage": usage}}
    if entrypoint:
        entry["entrypoint"] = entrypoint
    return json.dumps(entry)


def touch(path, day=TODAY):
    """Give a file a modification time on `day`, so the counter's midnight check sees it."""
    noon = datetime(day.year, day.month, day.day, 12).timestamp()
    os.utime(path, (noon, noon))


def write(path, *lines, partial="", day=TODAY):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write("".join(line + "\n" for line in lines) + partial)
    touch(path, day)


def counter(root, today=TODAY):
    return TokenCounter(root, today=lambda: today)


def test_counts_each_message_once_across_entries_and_forks(tmp_path):
    session = tmp_path / "-w-proj" / "a.jsonl"
    # One response split over three entries that repeat its usage, plus a user line.
    write(session, assistant("m1"), assistant("m1"), assistant("m1"), json.dumps({"type": "user"}))
    # A forked session copies m1 and adds m2.
    write(tmp_path / "-w-proj" / "b.jsonl", assistant("m1"), assistant("m2", inp=1, out=1, cache_write=0, cache_read=0))
    assert counter(tmp_path).update() == 1115 + 2


def test_only_today_and_subagents_included(tmp_path):
    write(tmp_path / "-w-a" / "s.jsonl", assistant("old", day=TODAY - timedelta(days=1)), assistant("new"))
    write(tmp_path / "-w-a" / "s" / "subagents" / "agent-1.jsonl", assistant("sub"))
    assert counter(tmp_path).update() == 2 * 1115


def test_reads_only_new_lines_and_waits_for_partial_ones(tmp_path):
    path = tmp_path / "-w" / "s.jsonl"
    write(path, assistant("m1"), partial=assistant("m2")[:20])
    c = counter(tmp_path)
    assert c.update() == 1115
    with path.open("a") as fh:
        fh.write(assistant("m2")[20:] + "\n")
    touch(path)
    assert c.update() == 2 * 1115


def test_skips_files_untouched_since_midnight(tmp_path):
    path = tmp_path / "-w" / "s.jsonl"
    write(path, assistant("m1"))
    yesterday = datetime(TODAY.year, TODAY.month, TODAY.day).timestamp() - 3600
    os.utime(path, (yesterday, yesterday))
    assert counter(tmp_path).update() == 0


def test_starts_over_each_day(tmp_path):
    days = [TODAY]
    path = tmp_path / "-w" / "s.jsonl"
    write(path, assistant("m1"))
    c = TokenCounter(tmp_path, today=lambda: days[0])
    assert c.update() == 1115
    days[0] = TODAY + timedelta(days=1)
    write(path, assistant("m2", day=days[0]), day=days[0])
    assert c.update() == 1115  # only the new day's message


def test_replaced_file_is_reread_without_double_counting(tmp_path):
    path = tmp_path / "-w" / "s.jsonl"
    write(path, assistant("m1"), assistant("m2"))
    c = counter(tmp_path)
    assert c.update() == 2 * 1115
    path.unlink()
    write(path, assistant("m1"))  # a new, shorter file
    write(path, assistant("m3"))
    assert c.update() == 3 * 1115


def noon(day):
    return datetime(day.year, day.month, day.day, 12).timestamp()


def test_opencode_tokens_add_up_and_survive_a_restart(tmp_path):
    path = tmp_path / "state" / "opencode-tokens.json"
    c = OpenCodeTokens(path, today=lambda: TODAY)
    assert c.today() == 0
    c.add(100, noon(TODAY))
    c.add(23, noon(TODAY))
    assert c.today() == 123
    assert OpenCodeTokens(path, today=lambda: TODAY).today() == 123


def test_opencode_tokens_start_over_each_day(tmp_path):
    days = [TODAY]
    path = tmp_path / "opencode-tokens.json"
    c = OpenCodeTokens(path, today=lambda: days[0])
    c.add(100, noon(TODAY))
    days[0] = TODAY + timedelta(days=1)
    assert c.today() == 0
    assert OpenCodeTokens(path, today=lambda: days[0]).today() == 0
    c.add(100, noon(TODAY))  # a late message from yesterday
    c.add(7, noon(days[0]))
    assert c.today() == 7


def test_opencode_tokens_ignore_a_bad_state_file(tmp_path):
    path = tmp_path / "opencode-tokens.json"
    path.write_text("not json")
    c = OpenCodeTokens(path, today=lambda: TODAY)
    c.add(5, noon(TODAY))
    assert c.today() == 5


def test_counts_each_kind_of_token(tmp_path):
    # One message with a real day's Opus 5.5 mix: cache reads dwarf everything else.
    write(
        tmp_path / "-w" / "s.jsonl", assistant("m1", inp=616, out=292_877, cache_write=731_069, cache_read=50_010_027)
    )
    write(tmp_path / "-w" / "t.jsonl", assistant("m2", inp=1, out=2, cache_write=3, cache_read=4))
    c = counter(tmp_path)
    assert c.update() == 51_034_589 + 10
    assert c.tokens == Tokens(input=617, output=292_879, cache_write=731_072, cache_read=50_010_031)
    assert c.tokens.total == c.total


def test_kinds_start_over_each_day(tmp_path):
    days = [TODAY]
    path = tmp_path / "-w" / "s.jsonl"
    write(path, assistant("m1"))
    c = TokenCounter(tmp_path, today=lambda: days[0])
    c.update()
    days[0] = TODAY + timedelta(days=1)
    c.update()
    assert c.tokens == Tokens()


def test_tokens_add_up_by_kind():
    a, b = Tokens(input=1, output=2, cache_write=3, cache_read=4), Tokens(other=5, cache_read=6)
    assert a + b == Tokens(1, 2, 3, 10, 5) and (a + b).total == 21
    summary = UsageSummary(claude_code=a, opencode=b)
    assert summary.all == a + b and UsageSummary().all.total == 0


def test_opencode_kinds_fold_reasoning_into_output_and_keep_the_rest_as_other():
    kinds = {"input": 1, "output": 2, "reasoning": 3, "cache_read": 4, "cache_write": 5}
    assert opencode_kinds(15, kinds) == {"input": 1, "output": 5, "cache_write": 5, "cache_read": 4, "other": 0}
    assert opencode_kinds(20, kinds)["other"] == 5  # tokens the kinds don't account for
    assert opencode_kinds(7, None) == {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "other": 7}
    assert opencode_kinds(3, {"input": "x", "output": True, "cache_read": -1})["other"] == 3  # junk ignored


def test_opencode_tokens_by_kind_survive_a_restart(tmp_path):
    path = tmp_path / "opencode-tokens.json"
    c = OpenCodeTokens(path, today=lambda: TODAY)
    c.add(15, noon(TODAY), {"input": 1, "output": 2, "reasoning": 3, "cache_read": 4, "cache_write": 5})
    c.add(9, noon(TODAY))  # from a plugin installed before the breakdown
    expected = Tokens(input=1, output=5, cache_write=5, cache_read=4, other=9)
    assert c.tokens() == expected and c.today() == 24
    assert OpenCodeTokens(path, today=lambda: TODAY).tokens() == expected
    saved = json.loads(path.read_text())
    assert saved["total"] == 24 and saved["kinds"]["other"] == 9


def test_opencode_state_saved_before_the_breakdown_loads_as_other(tmp_path):
    path = tmp_path / "opencode-tokens.json"
    path.write_text(json.dumps({"day": TODAY.isoformat(), "total": 4_088_254}))
    c = OpenCodeTokens(path, today=lambda: TODAY)
    assert c.tokens() == Tokens(other=4_088_254)
    c.add(10, noon(TODAY), {"cache_read": 10})
    assert c.tokens() == Tokens(cache_read=10, other=4_088_254)


def test_compact_lives_in_usage_too():
    from agentbar import plugin

    assert compact(50_279_775) == "50M" and plugin.compact is compact


def test_transcripts_written_for_opencode_arent_counted_twice(tmp_path):
    # OpenCode drives Claude models through Claude Code's engine, which writes these;
    # the OpenCode plugin counts the same steps.
    write(tmp_path / "-w" / "s.jsonl", assistant("m1", entrypoint="opencode"), assistant("m2", entrypoint="cli"))
    write(tmp_path / "-w" / "t.jsonl", assistant("m3"))  # older transcripts have no entrypoint
    assert counter(tmp_path).update() == 2 * 1115
