"""Project icons: preview a mask, and add or remove it in the config. Used by
`agentbar icon` and the agentbar-icon skill.

An icon is a mask of "#" (lit) and "." (off), at most tile_width x 8, drawn in the
session's state colour in place of its label (layout.py). Editing works on the config's
text, not a TOML rewrite: only the one [projects."<folder>"] table changes, so comments
and everything else stay as written. Each edit is checked by loading the result with
config.load before it replaces the file.
"""

from __future__ import annotations

import os
import re
import shutil
import time
import tomllib
from pathlib import Path

from .config import ICON_MAX_ROWS, load, parse_icon
from .layout import ICON_ROWS, ICON_TOP

TILE_ROWS = 16  # the front display's height
LIT, OFF, BAR = "██", "· ", "▄▄"

PROJECTS_HEADER = re.compile(r"^[ \t]*\[[ \t]*projects[ \t]*\.")  # cheap filter; tomllib reads the key
ANY_HEADER = re.compile(r"^[ \t]*\[")


class IconError(ValueError):
    """The mask or the edit can't be used."""


def mask(text: str, tile_width: int = 18) -> tuple[str, ...]:
    """A mask's rows, checked the same way the config checks them."""
    try:
        return parse_icon(text, "\0", tile_width)
    except ValueError as exc:  # its messages start with the table name: "<where>.icon ..."
        raise IconError(str(exc).replace("\0.icon", "the icon")) from None


def preview(rows: tuple[str, ...], tile_width: int = 18, bar_height: int = 2) -> str:
    """The icon on a tile, as the bar draws it (centred in rows 2-9), with the state bar
    along the bottom. Each pixel is two characters wide, so it isn't squashed."""
    width = len(rows[0])
    x0 = (tile_width - width) // 2
    y0 = ICON_TOP + (ICON_ROWS - len(rows)) // 2
    lines = ["┌" + "──" * tile_width + "┐"]
    for y in range(TILE_ROWS):
        if y >= TILE_ROWS - bar_height:
            cells = [BAR] * tile_width
        else:
            row = rows[y - y0] if 0 <= y - y0 < len(rows) else ""
            cells = [LIT if 0 <= x - x0 < len(row) and row[x - x0] == "#" else OFF for x in range(tile_width)]
        lines.append("│" + "".join(cells) + "│")
    lines.append("└" + "──" * tile_width + "┘")
    lines.append(f"{width}x{len(rows)} (at most {tile_width}x{ICON_MAX_ROWS})")
    return "\n".join(lines)


def folder_key(folder: str, home: str | None = None) -> str:
    """The folder as a config key: absolute, with the home folder as "~"."""
    path = os.path.normpath(os.path.abspath(os.path.expanduser(folder)))
    home = os.path.normpath(home or os.path.expanduser("~"))
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


def _same_folder(a: str, b: str) -> bool:
    expand = lambda p: os.path.normpath(os.path.expanduser(p))  # noqa: E731 - as config.py matches
    return expand(a) == expand(b)


def _toml_key(key: str) -> str:
    return '"' + key.replace("\\", "\\\\").replace('"', '\\"') + '"'


def table_text(key: str, rows: tuple[str, ...]) -> str:
    return f'[projects.{_toml_key(key)}]\nicon = """\n' + "\n".join(rows) + '\n"""\n'


def _header_key(line: str) -> str | None:
    """The folder of a [projects."<folder>"] header line, in any TOML quoting, else None."""
    if not PROJECTS_HEADER.match(line):
        return None
    try:
        table = tomllib.loads(line.strip()).get("projects")
    except tomllib.TOMLDecodeError:
        return None
    return next(iter(table)) if isinstance(table, dict) and len(table) == 1 else None


def _is_trailing(line: str) -> bool:
    """A blank or comment line: after a table's last line, it belongs to what follows."""
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _find_table(text: str, key: str) -> tuple[int, int] | None:
    """The character span of this folder's [projects."<folder>"] table: its header to its
    last line. Blank and comment lines before the next table stay with that table. Walking
    back stops at the icon's closing quotes, so mask rows are never taken for comments."""
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    for i, line in enumerate(lines):
        found = _header_key(line)
        if found is None or not _same_folder(found, key):
            continue
        end = next((j for j in range(i + 1, len(lines)) if ANY_HEADER.match(lines[j])), len(lines))
        while end > i + 1 and _is_trailing(lines[end - 1]):
            end -= 1
        return offsets[i], offsets[end]
    return None


def _projects(text: str) -> dict:
    try:
        return tomllib.loads(text).get("projects", {})
    except tomllib.TOMLDecodeError as exc:
        raise IconError(f"the config isn't valid TOML: {exc}") from None


def set_icon(text: str, folder: str, rows: tuple[str, ...]) -> str:
    """Config text with this folder's icon set: its table replaced in place, or appended."""
    key = folder_key(folder)
    span = _find_table(text, key)
    if span is None:
        if any(_same_folder(k, key) for k in _projects(text)):
            raise IconError(f"{key} is set in a form agentbar can't edit; change its icon by hand")
        sep = "" if not text else ("\n" if text.endswith("\n") else "\n\n")
        return text + sep + table_text(key, rows)
    start, end = span
    return text[:start] + table_text(key, rows) + text[end:]


def remove_icon(text: str, folder: str) -> str:
    """Config text without this folder's table."""
    key = folder_key(folder)
    span = _find_table(text, key)
    if span is None:
        if any(_same_folder(k, key) for k in _projects(text)):
            raise IconError(f"{key} is set in a form agentbar can't edit; remove its icon by hand")
        raise IconError(f"no icon for {key}")
    start, end = span
    before, after = text[:start].rstrip("\n"), text[end:].lstrip("\n")
    out = before + ("\n\n" if before and after else "") + after
    return out.rstrip("\n") + "\n" if out.strip() else ""


def icons(path: Path) -> dict[str, tuple[str, ...]]:
    """The configured icons, by folder as written in the config."""
    if not path.exists():
        return {}
    cfg = load(path)  # checks every icon, as the daemon would
    out = {}
    for folder in _projects(path.read_text()):
        rows = cfg.layout.icons.get(os.path.normpath(os.path.expanduser(folder)))
        if rows is not None:
            out[folder] = rows
    return out


def write_config(path: Path, text: str) -> Path | None:
    """Check text loads as a config, back the old file up, and replace it. Returns the
    backup's path, if there was a file to back up."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    try:
        load(tmp)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        tmp.unlink(missing_ok=True)
        raise IconError(f"the edited config wouldn't load, so it wasn't saved: {exc}") from None
    backup = None
    if path.exists():
        backup = path.with_name(f"{path.name}.agentbar-backup-{int(time.time())}")
        shutil.copy2(path, backup)
    os.replace(tmp, path)
    return backup
