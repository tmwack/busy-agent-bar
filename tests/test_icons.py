import os

import pytest

from agentbar import cli, icons
from agentbar.config import load

CONFIG = '''# my config
[busybar]
host = "10.0.4.20"

[projects."~/src/a"]
icon = """
.##.
#..#
"""

# plugin settings
[plugin]
builtin = "tokens"
'''
SQUARE = ("##", "##")


def test_mask_uses_the_configs_check_and_reads_well():
    assert icons.mask("\n.#.\n###\n\n") == (".#.", "###")
    assert icons.mask("#\n###") == ("#..", "###")  # padded
    with pytest.raises(icons.IconError, match=r"^the icon may only use"):
        icons.mask("ab")
    with pytest.raises(icons.IconError, match=r"^the icon has no lit pixels"):
        icons.mask("....")
    with pytest.raises(icons.IconError, match=r"^the icon is 19x1; the most is 18x8"):
        icons.mask("#" * 19)
    with pytest.raises(icons.IconError, match="is 1x9"):
        icons.mask("#\n" * 9)


def test_preview_places_the_icon_where_the_bar_draws_it():
    lines = icons.preview(("##", "#.")).splitlines()
    assert len(lines) == 1 + 16 + 1 + 1  # frame, 16 rows, frame, size
    # 2 wide in 18: columns 8-9. 2 tall in rows 2-9: rows 5-6.
    assert lines[1 + 5] == "│" + icons.OFF * 8 + icons.LIT * 2 + icons.OFF * 8 + "│"
    assert lines[1 + 6] == "│" + icons.OFF * 8 + icons.LIT + icons.OFF * 9 + "│"
    assert lines[1 + 14] == lines[1 + 15] == "│" + icons.BAR * 18 + "│"  # the state bar
    assert lines[-1] == "2x2 (at most 18x8)"


def test_folder_key_is_absolute_with_home_as_tilde(tmp_path, monkeypatch):
    assert icons.folder_key("/Users/me/src/x/", home="/Users/me") == "~/src/x"
    assert icons.folder_key("/opt/x/../y", home="/Users/me") == "/opt/y"
    monkeypatch.chdir(tmp_path)
    assert icons.folder_key("sub", home="/nowhere") == str(tmp_path / "sub")


def test_set_replaces_a_table_in_place_and_keeps_everything_else():
    out = icons.set_icon(CONFIG, os.path.expanduser("~/src/a"), SQUARE)  # absolute path, same folder
    assert out == CONFIG.replace(".##.\n#..#\n", "##\n##\n")
    assert "# plugin settings\n[plugin]" in out  # the comment stays with the next table


def test_set_appends_a_new_folder():
    out = icons.set_icon(CONFIG, "~/src/b", SQUARE)
    assert out == CONFIG + '\n[projects."~/src/b"]\nicon = """\n##\n##\n"""\n'
    assert icons.set_icon("", "~/src/b", SQUARE) == '[projects."~/src/b"]\nicon = """\n##\n##\n"""\n'


def test_set_finds_tables_in_any_quoting():
    text = "[projects.'~/src/a']\nicon = '''\n#\n'''\n"
    assert icons.set_icon(text, "~/src/a", SQUARE) == '[projects."~/src/a"]\nicon = """\n##\n##\n"""\n'
    text = '[projects."~/src/caf\\u00e9"]\nicon = "#"\n'
    assert icons.set_icon(text, "~/src/café", SQUARE).startswith('[projects."~/src/café"]')


def test_set_refuses_a_form_it_cant_edit():
    text = '[projects]\n"~/src/a" = { icon = "#" }\n'
    with pytest.raises(icons.IconError, match="by hand"):
        icons.set_icon(text, "~/src/a", SQUARE)


def test_remove_drops_only_that_table():
    out = icons.remove_icon(CONFIG, "~/src/a")
    assert out == '# my config\n[busybar]\nhost = "10.0.4.20"\n\n# plugin settings\n[plugin]\nbuiltin = "tokens"\n'
    with pytest.raises(icons.IconError, match="no icon or emoji for ~/src/b"):
        icons.remove_icon(CONFIG, "~/src/b")
    assert icons.remove_icon('[projects."/x"]\nicon = "#"\n', "/x") == ""


def test_write_config_checks_backs_up_and_replaces(tmp_path):
    path = tmp_path / "config.toml"
    assert icons.write_config(path, CONFIG) is None  # nothing to back up
    backup = icons.write_config(path, icons.set_icon(CONFIG, "~/src/b", SQUARE))
    assert backup.read_text() == CONFIG and "~/src/b" in path.read_text()
    with pytest.raises(icons.IconError, match="wouldn't load"):
        icons.write_config(path, "[nonsense]\n")
    assert "~/src/b" in path.read_text() and not (tmp_path / "config.toml.tmp").exists()
    assert load(path).layout.icons[os.path.expanduser("~/src/b")] == SQUARE


def test_icon_command_previews_sets_lists_and_removes(tmp_path, capsys, monkeypatch):
    path = tmp_path / "config.toml"
    mask = tmp_path / "icon.txt"
    mask.write_text(".##.\n####\n")
    restarted = []
    monkeypatch.setattr(cli.install, "restart_agent", lambda: restarted.append(1) or True)

    assert cli.main(["icon", "preview", str(mask)]) == 0
    assert "4x2 (at most 18x8)" in capsys.readouterr().out
    assert cli.main(["icon", "--config", str(path), "set", "~/src/p", str(mask)]) == 0
    out = capsys.readouterr().out
    assert "icon for ~/src/p saved" in out and "daemon restarted" in out and restarted == [1]
    assert cli.main(["icon", "--config", str(path), "list"]) == 0
    assert capsys.readouterr().out.startswith("~/src/p\n┌")
    assert cli.main(["icon", "--config", str(path), "remove", "~/src/p", "--no-restart"]) == 0
    assert "launchctl kickstart" in capsys.readouterr().out and restarted == [1]
    assert cli.main(["icon", "--config", str(path), "list"]) == 0
    assert "no project icons" in capsys.readouterr().out

    mask.write_text("oops\n")
    assert cli.main(["icon", "--config", str(path), "set", "~/src/p", str(mask)]) == 1
    assert "the icon may only use" in capsys.readouterr().err


def test_icon_and_emoji_share_a_table_and_each_keeps_the_other():
    text = icons.set_project("", "~/src/a", rows=SQUARE)
    text = icons.set_project(text, "~/src/a", emoji="🦀")
    assert text == '[projects."~/src/a"]\nemoji = "🦀"\nicon = """\n##\n##\n"""\n'
    assert icons.set_project(text, "~/src/a", rows=("#",)).count("🦀") == 1  # new icon, emoji kept
    only_emoji = icons.remove_project(text, "~/src/a", emoji=False)
    assert only_emoji == '[projects."~/src/a"]\nemoji = "🦀"\n'
    assert icons.remove_project(only_emoji, "~/src/a", icon=False) == ""  # last one gone: the table goes
    with pytest.raises(icons.IconError, match="no icon for ~/src/a"):
        icons.remove_project(only_emoji, "~/src/a", emoji=False)
    with pytest.raises(icons.IconError, match="give an icon, an emoji, or both"):
        icons.set_project(text, "~/src/a")


def test_emoji_is_checked_like_the_config():
    assert icons.emoji(" 👩‍💻 ") == "👩‍💻"
    with pytest.raises(icons.IconError, match=r"^the emoji must be one emoji"):
        icons.emoji("two words")


def test_icon_command_sets_and_removes_an_emoji_on_its_own(tmp_path, capsys, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setattr(cli.install, "restart_agent", lambda: True)
    monkeypatch.setattr("sys.stdin", None)  # an --emoji alone must not read a mask from stdin
    assert cli.main(["icon", "--config", str(path), "set", "~/src/p", "--emoji", "🦀"]) == 0
    assert "emoji 🦀 for ~/src/p saved" in capsys.readouterr().out
    assert load(path).notch.emojis == {os.path.expanduser("~/src/p"): "🦀"}
    assert cli.main(["icon", "--config", str(path), "list"]) == 0
    assert capsys.readouterr().out == "~/src/p   emoji 🦀\n"
    assert cli.main(["icon", "--config", str(path), "remove", "~/src/p", "--emoji"]) == 0
    assert "emoji for ~/src/p removed" in capsys.readouterr().out and path.read_text() == ""
