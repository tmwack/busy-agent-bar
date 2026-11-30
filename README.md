# agentbar

Shows what your coding agents are doing (working, waiting for you, or done) at a
glance, without switching to the terminal.

**Where it shows**, in any mix (`[output] heads`; see [Heads](#heads)):

- **[BUSY Bar](#busy-bar-head):** a tile per session on the bar's LED front display,
  up to three, with a square for each subagent.

  ![agentbar demo on a BUSY Bar: session tiles going through working, needs input, done and idle](docs/demo.gif)

- **[Notch](#notch-head):** a glyph per session in a black "ear" that makes the MacBook
  notch look wider, with today's token count on the other side.

  ![The notch on a MacBook Air, widened by agentbar's black ears: today's token count, 5.3M, on the left, and one working session on the right](docs/notch.jpg)

- **[Menubar](#menubar-head):** a glyph per session in the macOS menubar.

The notch and the menubar both open a dropdown that lists every session, its
subagents, and today's tokens by kind.

**Which agents:**

- **[Claude Code](https://code.claude.com)**, through its hooks.
- **[OpenCode](https://opencode.ai)** 2.x, through a server plugin.

Both can run at once. The core is harness-agnostic, so others can be added (see
[Adding a harness](#adding-a-harness)).

## Features

- **Four states at a glance**, told apart by colour and motion, not colour
  alone:
  - needs input: amber, blinking
  - working: green, a segment bouncing along the bar
  - done: a solid, still green bar
  - idle: dim steel blue
- **Subagents** each get a small square on their session's tile. It spins
  while the agent works, blinks amber when the agent needs you, and pulses
  once when the agent finishes.
- **Readable labels:** the initials of the session name (Claude Code's
  `claude --name` or `/rename`, or a name you give an OpenCode session), or of
  the project folder.
- **Only sessions you're using:** a session appears after its first prompt.
  Claude Code's spare background processes stay off the bar.
- **Steps aside for the BUSY timer** and comes back when it ends.
- **Project icons:** a small pixel icon in place of a project's label; ask your agent
  to draw one with the `agentbar-icon` skill. See [Project icons](#project-icons).
- **Hands-off:** runs as a launchd agent. It adds Claude Code hooks without
  touching your other hooks, and drops a single plugin file into OpenCode's
  plugins folder.
- **`agentbar demo`** shows it all off; `agentbar screen` captures what the
  bar is showing.

## Install (macOS)

### What you need

- macOS.
- A BUSY Bar connected over USB. Wi-Fi works too; see [Config](#config). With only
  the [menubar](#menubar-head) or the [notch](#notch-head) head, no bar is needed.
- [Claude Code](https://code.claude.com), [OpenCode](https://opencode.ai) 2.x, or
  both.
- [uv](https://docs.astral.sh/uv/). It fetches Python 3.11 or later by itself, so
  the macOS system Python (3.9) is fine. Install it with `brew install uv`.

### 1. Get agentbar

```sh
git clone git@github.com:tmwack/busy-agent-bar.git
cd busy-agent-bar
uv tool install --editable .     # puts `agentbar` and `agentbar-hook` in ~/.local/bin
uv tool update-shell             # once, if ~/.local/bin isn't on your PATH yet
```

`--editable` runs the code straight from the clone, so a `git pull` updates it
(see [Updating](#updating)). To pin a copy instead, run `uv tool install .`.

### 2. Check the bar

Plug the bar in over USB, then start the daemon in the foreground for a moment:

```sh
agentbar run -v                  # Ctrl-C to stop
```

The log should say `listening on …` and draw without errors. For Wi-Fi, set
`host` and `token` under `[busybar]` in `~/.config/agentbar/config.toml` first.

No bar, or want the menubar or notch too? Try `agentbar run --head menubar -v`
or `--head notch -v` (repeat `--head` for several), then make it stick with
`[output] heads` in the config. See [Heads](#heads).

### 3. Install the integrations and the background agent

```sh
agentbar install
```

This sets up each harness it finds, then loads the launchd agent
`com.agentbar.daemon`, which keeps the daemon running and starts it at login.
Re-running it is safe.

- **Claude Code** (found if `~/.claude` exists): hooks in
  `~/.claude/settings.json`. `install` backs the file up first
  (`settings.json.agentbar-backup-<time>`) and leaves other hooks untouched. Hooks
  take effect in new Claude Code sessions.
- **The `agentbar-icon` skill** (for [project icons](#project-icons)): one copy, in
  `~/.claude/skills` when Claude Code is here (OpenCode reads that folder too), else
  in `~/.config/opencode/skills`. It won't overwrite a skill of yours with that name.
- **OpenCode** (found if `opencode` is on your PATH or `~/.config/opencode`
  exists): the plugin file `~/.config/opencode/plugins/agentbar.ts`. OpenCode
  loads it by itself, with no restart, for every project. Nothing else in your
  OpenCode config changes. If a file by that name that isn't agentbar's is already
  there, `install` stops rather than overwrite it.

Choose harnesses yourself with `--harness claude` or `--harness opencode`
(repeatable). `--no-agent` installs only the integrations, with no launchd agent.

### 4. Check it works

Start a session in either harness and send a prompt. A tile appears on the bar
(or a glyph in the menubar or beside the notch), and `agentbar status` lists the
session:

```
bar: ok
plugin: built-in tokens  (ok, ran 12s ago)
WORKING          3s  /Users/you/src/my-project  (opencode ses_dd68 pid=None)
  └ WORKING      explore ses_dd679884
```

A session gets a tile only after its first prompt. OpenCode sessions show
`pid=None`; that's expected (see
[OpenCode state mapping](#opencode-state-mapping)). `agentbar demo` plays a
scripted show of every state, without needing a real session.

### Updating

```sh
cd busy-agent-bar && git pull
uv tool install --editable . --reinstall   # picks up new dependencies
agentbar install                 # refreshes the OpenCode plugin file and restarts the daemon
```

`--reinstall` matters when a pull adds a dependency (the menubar and notch added
PyObjC); `--editable` alone doesn't install it. The OpenCode plugin is a copy, so
re-run `agentbar install` after pulling for OpenCode to get plugin changes. To restart only the daemon (after a config edit,
say), run `launchctl kickstart -k gui/$(id -u)/com.agentbar.daemon`.

### Troubleshooting

- **Logs:** `~/Library/Logs/agentbar.log` for the daemon. OpenCode logs plugin
  loading to `~/.local/share/opencode/log/opencode.log`.
- **`daemon not reachable`:** the launchd agent isn't running. Check it with
  `launchctl print gui/$(id -u)/com.agentbar.daemon`, or re-run `agentbar install`.
- **`bar: unreachable`:** check the USB cable, or `host` / `token` for Wi-Fi.
- **`bar: yielding to BUSY`:** a BUSY timer is running. The tiles come back when
  it ends.
- **No OpenCode tiles:** check that `~/.config/opencode/plugins/agentbar.ts`
  exists and that `opencode plugin list` lists `agentbar`.
- **No menubar item:** check that `agentbar status` says `menubar: on`. macOS puts
  a new item at the left end of the status items, where a menubar overflow (`«`)
  or the notch can hide it. Hold ⌘ and drag it further right.
- **No notch shape:** `agentbar status` says which display it's on. It shows only
  on a display with a notch, and only while a session (or the token count) is
  there.
- **Command plugins** run under launchd's short `PATH`, so give them absolute
  paths.

### Uninstall

```sh
agentbar uninstall               # both harnesses' integrations and the launchd agent
uv tool uninstall agentbar
```

`uninstall --harness opencode` (or `claude`) removes just one harness.
`~/.config/agentbar/` (config) and `~/.local/state/agentbar/` (socket, OpenCode
token count) are left behind; delete them if you like.

## Heads

agentbar shows the same sessions on up to three heads, in any mix:

| Head | Shows | Needs |
| --- | --- | --- |
| [BUSY Bar head](#busy-bar-head) (`busybar`) | a tile per session on the bar's LED display | a BUSY Bar |
| [Menubar head](#menubar-head) (`menubar`) | a glyph per session in the macOS menubar | macOS |
| [Notch head](#notch-head) (`notch`) | a glyph per session in a black "ear" beside the notch | a MacBook with a notch |

Choose them with `[output] heads` in the [config](#config), then restart the daemon:

```toml
[output]
heads = ["busybar", "notch"]    # any of "busybar", "menubar", "notch"; default ["busybar"]
```

```sh
launchctl kickstart -k gui/$(id -u)/com.agentbar.daemon
```

To try a head once, stop the launchd agent and run `agentbar run --head notch -v` in
the foreground (`--head` is repeatable). The menubar and notch heads share one
[dropdown](#the-dropdown).

Every head shows a session only once it does something (a prompt, a tool call or a
subagent): Claude Code also starts sessions nobody is using, such as spare
background processes, and those stay off. `agentbar status` lists them as hidden.
Each session shows the most active state of the session and its subagents, so a
done session with a working subagent still shows as working.

### BUSY Bar head

![agentbar demo on a BUSY Bar: session tiles going through working, needs input, done and idle](docs/demo.gif)

**Turn it on:** it's the default (`heads = ["busybar"]`). Connect the bar over USB,
or set its Wi-Fi address and `token` under `[busybar]` in the [config](#config).

**Reading it:** the front display gets a region of `max_tiles` (3) tiles,
right-aligned. The 16 columns to its left are the [plugin](#plugin) area. Each tile
has:

- a 4-character label: initials, or a [project icon](#project-icons);
- a row of 2×2 squares, one per running subagent, in that agent's state colour (up
  to 6);
- a 2 px bar in the session's state colour underneath.

| State | Looks like |
| --- | --- |
| needs input | amber, blinking (bright/dim, 1 Hz) |
| working | green; a segment bounces between the bar's end caps (every 6 s), and working subagents' squares spin a bright pixel |
| done | green, a full, still bar; becomes idle after 1 hour |
| idle | steel-blue label over a dim steel-blue bar |

Working and done share green: working moves, done is still. Red is left out on
purpose: the bar's own BUSY focus timer is red. See `AGENTS.md` for the reasons behind
each colour.

The label is the initials of the session's name, set with `claude --name` or
`/rename` in Claude Code, or by renaming the session in OpenCode. Unnamed sessions
use the project folder (cwd basename) instead. Words are split on `-`, `_`, spaces
and case changes, and missing characters are filled with `-`:

| Name | Label |
| --- | --- |
| `busy-agent-bar` | `bab-` |
| `istari-rfc-equivalency` | `ire-` |
| `mcpTenancy` | `mt--` |
| `agentbar` | `a---` |
| `one-two-three-four-five` | `ottf` |

Sessions with the same label get a digit in place of the last character: `bab1`,
`bab2`.

Labels use the bar's `condensed` font (7 px tall, most letters 4 px wide), which
fills the tile: `bab-` is exactly 18 px. Four full-width letters with no `-`, `i`,
`j`, `l` or `r` (such as `abcd`, or a duplicate like `bab1`) are 1 px wider, and
`m`, `v`, `w`, `x` add another pixel each; the bar clips the overflow at the tile
edge. Rows 0–1 stay blank above the label. Descenders (`g j p q y`) reach row 10,
leaving one blank row above the squares instead of three.

**Behaviour:**

- **More sessions than tiles:** higher-priority states win a tile (needs input >
  working > done > idle), counting each session's subagents. Tiles stay in
  first-seen order. Squares follow the same rule within a tile.
- **BUSY timer:** while a native BUSY timer session runs, the bar refuses
  lower-priority drawings with `409`. The daemon clears its tiles and retries every
  5 s, redrawing once the session ends.
- **One app at a time:** while the plugin area is on, agentbar always has something
  on screen, so the bar's home screen doesn't show. See [Plugin](#plugin).

**Settings:** `[busybar]` (connection) and `[layout]`, `[layout.colors]` (tiles) in
the [config](#config). `agentbar screen` captures what the bar is showing.

### Menubar head

**Turn it on:** add `"menubar"` to `heads`. No bar needed.

**Reading it:** one glyph and label per session, such as `◆ bab  ◐ ire  ● mt`. The
labels are the [BUSY Bar head](#busy-bar-head)'s initials without the `-` padding
(`a---` shows as `a`). Each state has its own glyph shape, so you can tell them apart
without colour; on the bar, motion does that job:

| State | Looks like |
| --- | --- |
| needs input | `◆`, orange, blinking |
| working | `◐`, green |
| done | `●`, green |
| idle | `○`, grey |

The colours are macOS system colours, which suit light and dark menubars; the bar's
palette is tuned for its LEDs and too dark on screen.

**Behaviour:**

- **More sessions than `max_sessions`** show as `+N` after the ones with the most
  active states.
- **No sessions:** the item shows a dim `◌`, so you can still open the
  [dropdown](#the-dropdown).
- **Click the item** for the [dropdown](#the-dropdown).

**Settings:**

```toml
[menubar]
max_sessions = 5            # then "+N"
name_chars = 4
show_idle = true
blink = true                # needs input blinks
dim_alpha = 0.3             # the blink's off phase

[menubar.colors]            # optional; any state left out keeps its system colour
# needs_input = "#FFB000"
```

### Notch head

![The notch on a MacBook Air, widened by agentbar's black ears: today's token count, 5.3M, on the left, and one working session, a green half-filled circle labelled "as", on the right](docs/notch.jpg)

**Turn it on:** add `"notch"` to `heads`. No bar needed.

**Reading it:** the same glyphs and labels as the [Menubar head](#menubar-head), in a
black "ear" on the right of the notch, so the notch looks wider. With the `tokens`
[plugin](#plugin) on (the default), today's token count (such as `23M`) shows in grey
on a short ear on the left. It's a window above the menubar, not a status item, so it
sits right next to the notch. The black covers the notch too, a little wider and as
deep as the menubar, so there's no seam where the two meet.

| State | Looks like |
| --- | --- |
| needs input | `◆`, orange, blinking |
| working | `◐`, green |
| done | `●`, green |
| idle | `○`, grey |

**Behaviour:**

- **It covers the menubar items under it.** `max_width` (110 pt) caps it. When the
  glyphs with labels (`◐ bab  ◆ ire`) don't fit, it drops the labels (`◐ ◆ ●`). If even
  those don't fit, the least active sessions go into a `+N`. With the menubar head on
  too, its status item is the leftmost one, so the ear covers part of it. The token
  ear covers the end of an app's menus if they reach the notch.
- **Click the ear** for the [dropdown](#the-dropdown). Clicks anywhere else go
  through to the menubar.
- **Nothing to show, nothing drawn:** with no session and no token count, or on a
  display without a notch (external displays, older Macs; use the menubar head
  there). The ears follow display changes.
- **On every Space, and over fullscreen apps,** where the strip beside the notch is
  black anyway.

**Settings:**

```toml
[notch]
max_width = 110             # points right of the notch, padding included
max_sessions = 3
name_chars = 4
show_idle = true
labels = true               # false: glyphs only
blink = true
dim_alpha = 0.3

[notch.colors]              # optional, as [menubar.colors]
```

### The dropdown

Click the [menubar](#menubar-head) item or the [notch](#notch-head) ear for a
dropdown: each session's label, state, how long it has been in it, its folder (and
name, if set) and harness, then its subagents, indented. Below those are the
[plugin](#plugin) area as text (the time, or your command's output; its error if it
failed), today's tokens, and the bar's status when the bar is in use too.

Hover over `Tokens today: 55M` for a breakdown:

```
Cache reads: 53M (98%)
Cache writes: 791k (1.4%)
Output: 332k (0.6%)
Fresh input: 2.6k (<0.1%)
────
Claude Code: 51M
OpenCode: 4.0M
────
Cache reads are the conversation so far, re-read on every turn
```

Cache reads are nearly all of a typical day: every turn re-reads the cached
conversation. They are billed at a small fraction of the input price, so the big
number is mostly cheap tokens; on a subscription it isn't a bill at all. The counts
are tokens only; agentbar doesn't price them.

## Demo

`agentbar demo` plays scripted sessions through the running daemon, on whichever
heads are on, so you see the real layout and animations. The GIF in the
[BUSY Bar head](#busy-bar-head) section is the demo on a bar. Two scenes of about
16 s each:

| Scene | What it shows |
| --- | --- |
| `states` | One session goes through every state: working (bouncing segment) → needs input (amber blink) → done (solid green) → idle (steel blue). Then three sessions side by side |
| `agents` | A session starts three subagents, each a spinning square. One needs input, so its square and the label blink amber. The main turn finishes while the agents keep working, and each agent's square pulses once as it finishes |

While the demo plays, your real sessions are hidden. They keep being tracked
and come back as soon as the demo ends or you press Ctrl-C. The terminal prints
a caption for each step, so you can talk over it.

```sh
agentbar demo                    # both scenes, about 32 s
agentbar demo --scene agents     # one scene; repeat --scene to pick several
agentbar demo --loop             # repeat until Ctrl-C
agentbar screen --frames 4       # what the bar shows right now, captured 4 times
```

## Config

`~/.config/agentbar/config.toml`. Every key is optional; defaults shown.

```toml
[output]
heads = ["busybar"]         # any of "busybar", "menubar", "notch"; see Heads

[busybar]
host = "10.0.4.20"          # USB. For Wi-Fi: the bar's LAN IP plus `token`
# token = "1234"
application_name = "agentbar"
priority = 50

[layout]
# x = 0                     # left edge of the region; omit to right-align
tile_width = 18
gap = 1
max_tiles = 3
name_chars = 4              # label length
font = "condensed"          # tiny, small, normal, condensed, bold, ...
text_y = 0
bar_height = 2
agent_size = 2              # subagent squares, on top of the bar
agent_gap = 1
show_idle = true
dim_factor = 0.2            # blink "off" brightness for needs input
shimmer = true              # animate working sessions and agents
shimmer_width = 5           # width of the bouncing segment
shimmer_factor = 0.6        # brightness of a working agent's square behind its pixel

[layout.colors]
working = "#00C850"
needs_input = "#FFC000"
done = "#00C850"
idle = "#385868"

[layout.text_colors]        # label colour, where it differs from the bar
idle = "#6090A8"

[timing]
done_decay_s = 3600
session_ttl_s = 7200        # only for sessions whose process couldn't be found
blink_period_s = 1.0
shimmer_step_s = 1.0        # seconds per animation frame (6 per bounce, 4 per spin)
busy_retry_s = 5.0
refresh_s = 60.0
```

### Project icons

Give a project a small pixel icon instead of its 4-character label. Draw it with
`#` (lit) and `.` (off), at most 18 wide and 8 tall.

The easiest way is to ask your agent: `agentbar install` adds an **`agentbar-icon`
skill** that Claude Code and OpenCode both pick up. Ask for "an agentbar icon for this
project" and the agent asks what it should show, draws it, shows you a preview, and
saves it once you're happy.

Or use the `agentbar icon` command yourself:

```sh
agentbar icon preview icon.txt          # check a mask and see it on a tile (or pipe it in)
agentbar icon set ~/src/my-app icon.txt # save it for that folder; restarts the daemon
agentbar icon list                      # the icons you have
agentbar icon remove ~/src/my-app       # back to the label
```

`set` and `remove` change only that folder's entry in the config, back the file up
first, and refuse an edit that wouldn't load. The entry they write looks like this:

```toml
[projects."~/src/twack/busy-agent-bar"]
icon = """
....##....
..######..
.#..##..#.
.########.
..#....#..
...####...
"""
```

The icon applies to sessions started in that folder or any folder under it. If
several entries match, the deepest folder wins. It's drawn in the session's state
colour, like the label, so it still blinks amber when the session needs you.
If you edit the config by hand, restart the daemon afterwards: `launchctl kickstart -k
gui/$(id -u)/com.agentbar.daemon`.

### Plugin

One plugin draws in the columns left of the tiles: a 16×16 px area with the default
layout. Two are built in, chosen with `builtin`:

| `builtin` | Shows |
| --- | --- |
| `tokens` (default) | Today's Claude Code and OpenCode tokens, all sessions and subagents together, such as `5.8M`. It counts input, output (and reasoning) and prompt-cache writes and reads, so it runs high. Updates every `interval_s`. With the [notch](#notch-head) head on, the count also shows left of the notch. |
| `clock` | The time in grey, and a line along the bottom that fills as the hour passes. Updates as each minute starts. |

```toml
[plugin]
builtin = "clock"
```

`tokens` reads Claude Code's session transcripts in `~/.claude/projects`, counting
each message once (Claude Code repeats a message's usage across several transcript
entries, and copies messages into forked sessions). After the first pass it reads
only what was added since. OpenCode tokens are counted as each model step finishes,
from the agentbar OpenCode plugin, and the day's total is kept across daemon
restarts; steps that finish while the daemon isn't running aren't counted. The
[dropdown](#the-dropdown) breaks the count down by kind. An
OpenCode plugin installed before that breakdown sends only totals, which show as
"Not broken down" until `agentbar install` refreshes it. Tokens counted before the
refresh stay that way for the rest of the day.

To show something else, give a command. agentbar runs it every `interval_s` seconds
and draws what it prints in place of the built-in:

```toml
[plugin]
command = "/Users/you/bin/bar-weather"   # run with /bin/sh -c
interval_s = 30                          # at least 1
timeout_s = 5
```

To turn the plugin area off, set `enabled = false` under `[plugin]`.

The command prints either **one line of text** (shown in the `small` font, white,
from the left edge) or **JSON** with up to 20 elements, in coordinates inside the
area (x 0–15, y 0–15):

```json
{"elements": [
  {"type": "text", "x": 0, "y": 3, "text": "10:20", "font": "small", "color": "#909090"},
  {"type": "rectangle", "x": 0, "y": 14, "width": 6, "height": 1, "fill_colors": ["#385868"]},
  {"type": "xpmbitmap", "x": 12, "y": 0, "data": "! XPM2\n2 2 2 1\n. c none\n# c #FFC000\n#.\n.#\n"}
]}
```

- Element types: `text` (`text`, `font`, `color`, `width`), `rectangle` (`width`,
  `height`, `fill`, `fill_colors`, `border_width`, `border_color`, `radius`) and
  `xpmbitmap` (inline XPM2 pixel art in `data`, up to 32 colours, `c none` for
  transparent). Text and rectangles are clipped to the area. Other fields are
  ignored, and agentbar sets the ids itself.
- If the command fails, times out or prints something unusable, the area shows a
  small amber `!` and `agentbar status` shows the error. The next good run
  replaces it.
- The daemon runs under launchd, where `PATH` is only
  `/usr/bin:/bin:/usr/sbin:/sbin`, so use absolute paths.
- `examples/clock.sh` is the built-in clock written as a command plugin, a
  starting point for your own.

The bar shows one application at a time. While the plugin is on, agentbar always
has something on screen, so the bar's own home screen doesn't appear. Set
`enabled = false` to get it back when no session has a tile.

## Development

### How it works

```
Claude Code hooks ──> agentbar-hook ───────┐
                      stdlib-only,         │
                      always exit 0        ├─(unix socket)──> agentbar daemon ────┬─ layout → sink ──(HTTP)──> BUSY Bar
OpenCode events ────> agentbar.ts plugin ──┘                  adapter → registry  ├─ menubar snapshot ──> NSStatusItem
                      no dependencies,                        → frame             └─ the same snapshot ──> black ear by the notch
                      never throws
```

Each output is a head (`heads.py`). Every tick the daemon builds one frame (the
sessions, the blink and animation phases, the plugin's drawing) and hands it to each
head. With the menubar or the notch on, AppKit runs on the main thread and the
daemon's asyncio loop on a second thread.

### Claude Code state mapping

See `src/agentbar/adapters/claude_code.py`. In short:

- `UserPromptSubmit`, `PreToolUse`, `PostToolUse` → working
- `PermissionRequest`, `AskUserQuestion`, `Notification` (permission prompt) → needs input
- `Stop` → done
- `SessionEnd` → removed
- `SubagentStart` / `SubagentStop` → subagent square added / removed

Hooks fired inside a subagent carry `agent_id`. They change that subagent's
square, not the session, so a background agent doesn't flip a finished session
back to working. A `Stop` with no background tasks in flight clears any
leftover squares.

`idle_prompt` notifications are ignored, so a finished session stays "done"
instead of switching to "needs input".

Session names: `SessionStart` and `UserPromptSubmit` carry `session_title` when
the session has a custom name. A `/rename` shows on the tile after the next
prompt.

Liveness: on `SessionStart` and `UserPromptSubmit`, the forwarder records the
Claude Code PID (nearest non-shell ancestor, found with one `ps` call). The
daemon drops the session when that process exits. Long-running tools therefore
don't expire.

### OpenCode state mapping

See `src/agentbar/adapters/opencode.py`. In short:

- `session.execution.started`, `session.tool.called` → working
- `permission.asked`, `form.created` (the question tool) → needs input
- `permission.replied`, `form.replied` → working again
- `session.execution.succeeded` / `failed` / `interrupted` → done (Esc included)
- `session.deleted` / `session.archived` → removed

OpenCode runs subagents as child sessions. The plugin resolves each child to its
root session, so a subagent shows as a square on its parent's tile, and the square
goes when the child session's run ends.

OpenCode titles every session automatically. Those titles don't label tiles, which
stay labelled by project folder, until you rename the session yourself; then your
name labels it, as `/rename` does in Claude Code. The plugin learns when OpenCode
starts an auto-title and the daemon skips the rename that follows; any other rename
is yours. A title given when the session is created (`opencode run --title`) isn't
picked up.

Liveness: OpenCode sessions live in its background service, not in one process
each, and closing the TUI doesn't end them. A tile goes when the session is deleted
or archived, or `session_ttl_s` (2 h) after its last event.

### Running without a bar

Stop the launchd agent first, or set `AGENTBAR_SOCKET` to another path:

```sh
agentbar run --dry-run -v        # log the bar's drawing instead
agentbar run --head menubar -v   # or show sessions in the menubar only
agentbar run --head notch -v     # or beside the notch (--head is repeatable)
```

### Verify on the device

These are assumptions the code makes that couldn't be checked without a bar:

1. Re-posting an element with an existing `id` replaces it rather than adding
   a duplicate. Watch for flicker or ghosting when a tile changes state.
2. During a BUSY session, draws fail with 409 and the tiles reappear afterwards.
3. If `Stop` doesn't fire when you interrupt Claude with Esc, the tile stays
   "working" until the next prompt. (OpenCode reports interrupts.)

### Adding a harness

1. Add `adapters/<name>.py` with `SOURCE` and
   `normalize(payload, ts, pid) -> AgentEvent | None`.
2. Register it in `adapters/__init__.py`.
3. Get the harness's events to the daemon's socket:
   - hooks: point them at `agentbar-hook <SOURCE>`, and pass `--resolve-pid` on
     infrequent events. The forwarder sends only top-level scalar fields of the
     hook payload.
   - a harness plugin: send one JSON line per connection,
     `{"v": 1, "type": "event", "source": "<SOURCE>", "ts": …, "event_id": …, "payload": {…}}`,
     as `opencode_plugin.ts` does. `event_id` is optional; repeats of one are dropped.

### Tests and lint

```sh
uv run pytest
uv run ruff format     # format
uv run ruff check      # lint
```
