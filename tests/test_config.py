import sys

import pytest

from agentbar.config import DEFAULT_TEXT_COLORS, check_heads, load
from agentbar.model import AgentState


def test_text_colors_override_and_keep_defaults(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[layout.text_colors]\nworking = "#FFFFFF"\n')
    cfg = load(path)
    assert cfg.layout.text_colors[AgentState.WORKING] == "#FFFFFF"
    assert cfg.layout.text_colors[AgentState.IDLE] == DEFAULT_TEXT_COLORS[AgentState.IDLE]


def test_text_colors_must_be_hex(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[layout.text_colors]\nidle = "grey"\n')
    with pytest.raises(ValueError, match="text_colors"):
        load(path)


def test_shimmer_can_be_turned_off(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[layout]\nshimmer = false\n[timing]\nshimmer_step_s = 4.0\n")
    cfg = load(path)
    assert cfg.layout.shimmer is False and cfg.timing.shimmer_step_s == 4.0


ICON = """
...####...
..#    #..
.#.#..#.#.
"""


def test_project_icons_parse_and_expand_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", "/home/me")
    path = tmp_path / "config.toml"
    path.write_text(f'[projects."~/src/agentbar"]\nicon = """{ICON}"""\n')
    icons = load(path).layout.icons
    assert icons == {"/home/me/src/agentbar": ("...####...", "..#....#..", ".#.#..#.#.")}


@pytest.mark.parametrize(
    ("icon", "message"),
    [
        ("#" * 19, "the most is 18x8"),
        ("\n".join(["#"] * 9), "the most is 18x8"),
        ("..x..", "may only use"),
        ("....\n....", "no lit pixels"),
        ("", "no lit pixels"),
    ],
)
def test_bad_icons_are_rejected(tmp_path, icon, message):
    path = tmp_path / "config.toml"
    path.write_text(f'[projects."/w/p"]\nicon = """{icon}"""\n')
    with pytest.raises(ValueError, match=message):
        load(path)


def test_heads_default_to_the_bar(tmp_path):
    assert load(tmp_path / "missing.toml").output.heads == ["busybar"]


def test_heads_and_notch_options(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    path = tmp_path / "config.toml"
    path.write_text(
        '[output]\nheads = ["notch", "busybar", "notch"]\n'
        '[notch]\nmax_sessions = 2\nblink = false\n[notch.colors]\nneeds_input = "#FF8800"\n'
    )
    cfg = load(path)
    assert cfg.output.heads == ["notch", "busybar"]
    assert (cfg.notch.max_sessions, cfg.notch.blink) == (2, False)
    assert cfg.notch.colors == {AgentState.NEEDS_INPUT: "#FF8800"}  # the rest use system colours


@pytest.mark.parametrize(
    ("heads", "platform", "message"),
    [
        ([], "darwin", "non-empty list"),
        ("notch", "darwin", "non-empty list"),
        (["bar"], "darwin", "unknown head 'bar'"),
        (["notch"], "linux", "needs macOS"),
        (["busybar", "menubar"], "darwin", "menubar head was removed"),
    ],
)
def test_bad_heads_are_rejected(heads, platform, message):
    with pytest.raises(ValueError, match=message):
        check_heads(heads, platform)
    assert check_heads(["busybar"], "linux") == ["busybar"]  # the bar works anywhere


def test_a_config_for_the_removed_menubar_head_says_so(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[output]\nheads = ["menubar"]\n')
    with pytest.raises(ValueError, match='menubar head was removed; use "notch"'):
        load(path)
    path.write_text("[menubar]\nmax_sessions = 5\n")
    with pytest.raises(ValueError, match=r"^\[menubar\]: the menubar head was removed.*Delete the table"):
        load(path)


def test_notch_needs_one_session_at_least(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[notch]\nmax_sessions = 0\n")
    with pytest.raises(ValueError, match="max_sessions"):
        load(path)


def test_ragged_icon_rows_are_padded(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[projects."/w/p"]\nicon = """\n#\n###\n"""\n')
    assert load(path).layout.icons["/w/p"] == ("#..", "###")


def test_project_emoji_and_spin_settings(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        "[notch]\nspin_step_s = 0.25\n"
        '[projects."/w/p"]\nemoji = " 🦀 "\nicon = "#"\n'
        '[projects."/w/q"]\nemoji = "👩‍💻"\n'
    )
    cfg = load(path)
    assert cfg.notch.emojis == {"/w/p": "🦀", "/w/q": "👩‍💻"} and cfg.layout.icons == {"/w/p": ("#",)}
    assert cfg.notch.spin_step_s == 0.25 and cfg.notch.spin


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('[projects."/w/p"]\nemoji = ""\n', "must be one emoji"),
        ('[projects."/w/p"]\nemoji = "two words"\n', "no spaces"),
        ('[projects."/w/p"]\nemoji = 3\n', "must be one emoji"),
        ('[projects."/w/p"]\nemoji = "a\\u0007"\n', "must be one emoji"),  # a control character
        ('[projects."/w/p"]\ncolour = "red"\n', "only supports the keys 'icon' and 'emoji'"),
        ("[notch]\nemojis = {}\n", r"emojis go in \[projects"),
        ("[notch]\nspin_step_s = 0.05\n", "spin_step_s must be at least 0.1"),
    ],
)
def test_bad_emoji_and_spin_settings(tmp_path, toml, message):
    path = tmp_path / "config.toml"
    path.write_text(toml)
    with pytest.raises(ValueError, match=message):
        load(path)
