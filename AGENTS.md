# agentbar

Shows coding-agent session state on a BUSY Bar, beside the MacBook notch, or
both. The core is harness-agnostic; it ships
adapters for Claude Code (hooks) and OpenCode (a server plugin), and both can
feed the same heads at once.

`CLAUDE.md` only imports this file, so Claude Code and OpenCode read the same
notes.

## Decisions (settled with Tyler)

- **What it shows:** the session tiles show agent state only (working /
  needs input / done, plus idle): not usage quota, context %, or Anthropic
  service status. The plugin area is the exception, for whatever the user
  picks, including the built-in token count (Tyler, 2026-11-23).
- **Token breakdown:** the notch's dropdown has a `Tokens today` line
  whose submenu splits today's tokens by kind (cache reads, cache writes,
  output, fresh input) and by harness. Tokens only, no cost: on a Pro
  subscription the figure is never a bill, and a price table goes stale
  (Tyler, 2026-11-30). Day totals only, not per session. Cache reads are about
  98% of a typical day (50.0M of 51.0M on 2026-11-29), which is why the bare
  count looked so high. It's counted whenever the tokens built-in or the
  notch head is on.
- **Harnesses:** Claude Code and OpenCode, side by side (Tyler, 2026-11-29).
  OpenCode events come from a server plugin, not the OpenCode service's
  `/api/event` stream read by the daemon: the plugin is the documented
  extension point and keeps the daemon's socket protocol unchanged. OpenCode
  tiles are labelled by project folder, not by OpenCode's auto-generated
  session titles (Tyler, 2026-11-29), until you rename the session yourself:
  then your title labels the tile, as `/rename` does for Claude Code (Tyler,
  2026-11-30). The session doesn't record where its title came from
  (`metadata` stays null), so the plugin's `title` hook, which runs as each
  auto-title starts, tells the daemon (`session.title.generating`), and the
  registry ignores the rename that follows. The mark lives in the daemon, not
  the plugin, because several plugin instances may forward the events.
- **Session emoji and remembered OpenCode names** (Tyler, 2026-12-06): an
  emoji at the start of a session's name (`📰 e-ink dashboard`) labels it on
  the notch, ahead of the project's emoji and the initials; the bar skips it
  (`layout.name_emoji`) and falls back to the folder when the name is only an
  emoji. Only a first word with no letters or digits and something beyond
  ASCII counts. This covers several sessions started in one folder, which a
  folder emoji can't tell apart (both of Tyler's sessions ran in
  `~/src/agentic-src`). No `agentbar` command to set one: naming the session
  is the one place. Because OpenCode sends a rename once, and doesn't record
  whether a title is its own, the daemon remembers names you give OpenCode
  sessions (`names.py`, `opencode-names.json` in the state dir), restores one
  the first time it hears from that session, forgets it when the session is
  deleted, archived or renamed to nothing, or after 30 days. Claude Code needs
  none of this: its hook sends the name with every prompt. The README's
  "Session names" table lists the differences.
- **Clearing inactive sessions** (Tyler, 2026-12-06): `agentbar clear` and a
  "Clear N inactive sessions" item at the end of the notch's dropdown (only when
  N > 0) remove sessions that are done or idle (`top_state`, so a working
  subagent keeps one) with no event for `[timing] inactive_after_s` (300 s;
  Tyler asked for "not touched in the last 5 minutes"). Working and needs-input
  sessions are never cleared: one waiting for an answer can sit quiet for long.
  It only forgets them in the registry (`registry.clear_inactive`), so a cleared
  session comes back with its next event; remembered OpenCode names come back
  with it. The dropdown item's click reaches the daemon through
  `loop.call_soon_threadsafe`; its `_MenuTarget` is kept on `NotchApp` because a
  menu item's target is weak.
- **Where it runs:** a Python daemon on the same Mac as the harnesses, drawing
  through the bar's local HTTP API. Not a bsbctl plugin (bsbctl is Go-only).
  Not an on-device JS app: that runtime was WIP when this was decided
  (2026-11-13), and has since shipped (firmware 1.3.1, 2026-11-03: JerryScript,
  128-512 KB, HTTP/1.0 fetch, no WebSockets, native buttons and wheel). An app
  still couldn't replace the daemon, because only the Mac sees the agents'
  events; it could only take over drawing and buttons, polling the daemon. Not
  worth a second codebase unless the bar's `/api/status/ws` stream doesn't
  carry button presses (untested as of 2026-12-07).
- **Layout:** a region of side-by-side session tiles on the front display.
  The columns to its left (16 px by default) are the plugin area.
- **Plugin area:** one plugin at a time. Built-ins are picked with
  `[plugin] builtin`: `tokens` (the default since 2026-11-29, Tyler, so the
  notch shows the count too; today's Claude Code tokens across all sessions,
  counted by `usage.TokenCounter`; Tyler, 2026-11-23; since 2026-11-29 plus
  today's OpenCode tokens, `usage.OpenCodeTokens`) or `clock` (the default
  until then; `plugin.clock_output`, redrawn as each minute starts; Tyler,
  2026-11-18).
  A command (`[plugin] command`, `interval_s`, `timeout_s`) replaces it, and
  `enabled = false` turns the area off. agentbar runs the plugin and draws its
  output (one line of text, or JSON text / rectangle / xpmbitmap elements in
  area-local coordinates) as part of its own drawing. The built-in uses the same
  output contract as a command. Other apps can't
  share the screen (see Device facts: one application at a time). On failure
  the area shows an amber `!`, and `agentbar status` shows the error (Tyler,
  2026-11-18).
- **Subagents:** each running subagent gets a 2×2 square sitting on top of
  its session's bar (up to 6 per tile), coloured by that agent's state. The
  bar keeps the main session's state. The label takes the most active state
  of the session and its agents, so a done session with a working background
  agent has a green label over a still green bar with a spinning square. A square disappears on
  `SubagentStop`.
- **Sessions:** at most 3 at once. Three 18 px tiles take 56 px and leave
  16 px for the plugin area. Rotating through sessions is deferred.
- **Only sessions with activity get a tile:** a session is hidden until its
  first prompt, tool call or subagent. Claude Code fires `SessionStart` for
  processes nobody is using: the pre-started `bg-spare` process its
  background daemon keeps ready, the session of a `claude` used only to get
  back to a background session, and background sessions that never got a
  prompt. Running `claude` in a Macuake tab parked in `~/src/twack/charlie`
  put three such tiles on the bar (2026-11-14). Hiding "background" processes
  instead isn't an option: a session you're using can also run under the
  daemon's `--bg-pty-host`. `agentbar status` still lists hidden sessions.
- **Tile label:** 4 characters: initials of the session title (set with
  `--name` or `/rename` in Claude Code, or by renaming an OpenCode session),
  else of the cwd basename. Words split on `-`, `_`,
  spaces and case changes; missing characters are `-`. `busy-agent-bar` →
  `bab-`, `istari-rfc-equivalency` → `ire-`, `mcpTenancy` → `mt--`,
  `agentbar` → `a---`. Drawn in the `condensed` font at `y = 0`, so letters
  use rows 2–8 and rows 0–1 and 9–11 stay blank. Descenders (`g j p q y`)
  reach row 10, leaving one blank row above the squares, which is accepted.
  `bab-` fills the 18 px exactly. Four full-width letters (no `- i j l r`),
  or a duplicate digit (`bab1`), are clipped by 1 px, and each `m v w x` adds
  a pixel; also accepted.
- **Icon skill:** `agentbar install` adds an `agentbar-icon` skill (Tyler,
  2026-11-30): the agent asks what to show, draws the mask, previews it with
  `agentbar icon preview`, and saves it with `agentbar icon set`, which restarts
  the daemon. Since 2026-12-06 it also suggests a notch emoji (`set --emoji`). The skill never edits the config itself. One copy goes in
  `~/.claude/skills` when Claude Code is on the machine (OpenCode reads it too,
  confirmed 2026-11-30), else in OpenCode's skills folder; never both, since
  the id would be defined twice. No image-to-mask conversion yet.
- **Project icons:** per-user config (`[projects."<folder>"] icon = """…"""`)
  can replace the label with a one-colour pixel mask of `#` and `.`, at most
  18×8, centred in rows 2–9. It matches sessions whose cwd is that folder or
  below it, and the deepest folder wins. It's drawn in the label's state colour
  (and blinks), so the label spot keeps showing state. Full-colour icons were
  ruled out for that reason (Tyler, 2026-11-18).
- **Palette** (sent value → how it shows on the LEDs after gamma 2.8 →
  luminance):

  | State | Sent | Shows as | Luminance |
  | --- | --- | --- | --- |
  | needs input | amber `#FFC000` | `#FFB300` | 0.536 |
  | working | green `#00C850` | `#00BD38` | 0.365 |
  | done | green `#00C850` (solid, still) | `#00BD38` | 0.365 |
  | idle label | steel blue `#6090A8` | `#487C97` | 0.181 |
  | idle bar | dim steel blue `#385868` | `#204050` | 0.045 |

  Reasons, chosen with Tyler (sources read 2026-11-13):
  - **Done is a full, still green bar** (Tyler, 2026-11-14). It shares
    working's green; working moves (dark bar, bouncing segment) and done
    doesn't. A brief cyan done (warm-to-cool order) was tried the same day
    and dropped.
  - **No red.** The firmware already uses red for its own BUSY focus timer
    and status lights
    ([`busy_presets.c`](https://raw.githubusercontent.com/busy-app/busybar-firmware/HEAD/applications/main/busy/busy_presets.c),
    [`busy_timer_status_lights.c`](https://raw.githubusercontent.com/busy-app/busybar-firmware/HEAD/applications/services/busy_timer/busy_timer_status_lights.c)),
    and presence lights use red for "do not disturb"
    ([Teams](https://learn.microsoft.com/en-us/microsoftteams/presence-admins),
    page dated 2026-07-16).
  - **Prior art.** Amber for waiting follows other agent-status tools, e.g.
    [bsbctl](https://github.com/lxdb/bsbctl) and
    [busybar-ai-progress](https://github.com/alexsuslin/busybar-ai-progress).
    Green for done matches them too; they mostly use cyan or blue for
    working, which here is green told apart by motion.
  - **Brightness order.** Needs input is the brightest state; the old red
    was the dimmest.
  - **Idle is dim steel blue,** about half as bright as done, so a parked
    tile never outshines a finished one.
  - **Colour blindness.** The old red/orange/green set is the hardest one
    for red-green colour blindness
    ([Okabe & Ito](https://jfly.uni-koeln.de/color/), 2002, revised 2008).
    Each state now also has a non-colour cue:
- **Needs input:** amber plus blinking.
- **Working:** green, with motion. The session's bar goes dark except for
  its two outer columns (end caps) and a 5 px segment that bounces between
  them over four stops in six frames (1-2-3-4-3-2, touching a cap at either
  end; steps of 4, 3 and 4 px, so the two middle stops overlap on the bar's
  centre columns 8–9), one frame every `shimmer_step_s` (1 s), so a full bounce takes 6 s. A working agent's 2×2
  square is dim with one bright pixel stepping clockwise on the same frame
  clock (four frames per turn).
  That's about one draw a second. An earlier two-colour gradient shimmer
  (2026-11-14) didn't read as motion on the 2 px bar, so it was replaced.
  Labels stay still.
- **Done:** a full, still green bar.
- **Idle:** steel-blue label over a dim steel-blue bar, so idle tiles read
  as parked but the label stays legible.
- **BUSY timer active:** yield, i.e. hide the tiles until it ends.
- **Platform:** macOS. The bar is connected over USB.
- **Heads:** `[output] heads` picks where sessions show: `busybar` (the
  default), `notch`, or both; `agentbar run --head` overrides it. Every head
  gets the same frame from one registry, so demos and blinking stay in step.
- **Menubar head: removed** (Tyler, 2026-11-30). A status item with one glyph
  per session, added 2026-11-29, it was never seen working on screen (it sat
  behind the menubar's `«` overflow) and had no sample image. Its shared parts
  (the snapshot, glyphs, dropdown and AppKit host) moved into `notch.py` and
  `notch_app.py`. So Macs without a notch, and external displays, have no
  on-screen head now; only the bar. A config that still has `"menubar"` in
  `heads`, or a `[menubar]` table, fails to load with a message saying so
  (`config.REMOVED_MENUBAR`), rather than being ignored.
- **Notch head** (Tyler, 2026-11-29): `"notch"` in `[output] heads`. A status
  item can't sit by the notch (macOS places those), so the notch head is a
  borderless, transparent, non-activating `NSPanel` at `NSMainMenuWindowLevel + 1`
  (`canJoinAllSpaces | stationary | fullScreenAuxiliary | ignoresCycle`). It's
  placed with `NSScreen.auxiliaryTopLeftArea` / `auxiliaryTopRightArea`. The
  black shape covers the
  whole notch (from `OUTSET`, 3 pt, left of it) and the ear on its right, as
  deep as the menubar, with rounded bottom corners and concave top shoulders on
  both sides. An earlier ear that only met the notch (from 14 pt inside it, 32
  pt deep, from `safeAreaInsets.top`) showed a step at the notch's bottom
  corner (Tyler, 2026-11-29). At the 13" Air's default "looks like 1470x956", 1
  pt is about 1.74 physical pixels, so the notch's real bottom falls between
  round points; the menubar is 33 pt (32.5 pt of bar and a 1 px line), the
  inset 32. Drawn over the whole notch, no notch edge shows, so the depth needn't
  match it exactly. Depth: the menubar's (screen top minus `visibleFrame` top),
  at least the inset + 1 pt when the menubar is hidden.
  - Native glyphs, not a pixel copy of the tiles: one glyph and label per
    session. Each state has its own glyph shape (`◆` needs input, `◐` working,
    `●` done, `○` idle) as its non-colour cue; needs input also blinks.
  - Working turns (Tyler, 2026-12-06): the half-filled glyph steps through
    `◐ ◓ ◑ ◒` (clockwise), a quarter every `spin_step_s` (0.5 s, so a turn every
    2 s), on the daemon's frame clock (`Frame.mono`). All four are 12.0 pt wide
    in the menu bar font, like the other glyphs, so labels don't shift; braille
    and arc spinners were narrower and would have. The head asks for spin
    frames only while a shown session works, and only a turning glyph changes
    the snapshot.
  - Labels: the project's emoji (`[projects."<folder>"] emoji`, deepest folder
    wins, as icons) where one is set, else the bar's initials without the `-`
    padding (Tyler, 2026-12-06: OpenCode's folder initials were hard to read).
    No emoji is picked automatically. The emoji replaces the initials (`◐ 🦀`);
    the glyph beside it carries the state, since the emoji keeps its own
    colours. Emoji are 19 pt wide and as tall as text. Duplicates get an
    appended digit (`bab1`, `🦀2`). Project icons aren't drawn here.
  - macOS system colours (orange, green, secondary label) by default, with
    `[notch.colors]` overrides: the bar's palette is tuned for gamma 2.8 LEDs,
    and idle `#385868` almost vanishes on screen.
  - Sessions go in the right ear. The left ear holds the plugin's notch
    text, which is optional for a plugin: only the `tokens` built-in gives one
    (`plugin.tokens_notch`, the compact count, in grey), so the left ear shows
    only while that plugin is on (Tyler, 2026-11-29). It shows even with no
    session. It covers the end of an app's menus if they reach the notch, so
    it stays short. A future plugin may give a notch text too.
  - `max_width` (175 pt right of the notch; 110 until 2026-12-06, when Tyler
    wanted 3 sessions with labels, as on the bar) caps it, because the ear covers
    menubar items. Fitting order: glyphs with labels, then glyphs with only the
    emoji labels (an emoji says more than initials; added 2026-12-06, when three
    sessions dropped a live `🧪` label), then glyphs only, then the least active
    (newest among equals) sessions move into `+N`. Initials are always ASCII and
    emoji never are, which is how `fit` tells them apart.
  - Nothing to show (no session, no notch text) or no notched display:
    hidden (no pill). It re-locates on `NSApplicationDidChangeScreenParametersNotification`.
  - Fullscreen: shown, since the strip beside the notch is black there anyway.
  - Clicks: the window is only as big as the ears, so clicks elsewhere go
    through. Clicking an ear pops up the dropdown (`acceptsFirstMouse`, so one
    click does it). No hover-expand. Session rows do nothing when clicked
    (focusing the session's terminal is a separate idea).
  - The dropdown shows the plugin area as a line of text (text elements joined
    in reading order). The tokens built-in's line is replaced by the
    `Tokens today` line and its breakdown submenu.
  - Dark appearance on the panel, so labels are light on the black ear
    whatever the system appearance.
  - In-process PyObjC (`pyobjc-framework-Cocoa`, a darwin-only dependency,
    imported only with the notch on), not a Swift helper. AppKit owns the
    main thread; the daemon's asyncio loop runs on a worker thread, and
    snapshots cross over with `AppHelper.callAfter`. No Quit item: launchd's
    KeepAlive would restart the daemon.
- **OpenSpec** (Tyler, 2026-12-25): `openspec/` (the `spec-driven` schema) is for
  planning a change before coding it, and this project is where Tyler tries
  OpenSpec out. It isn't meant to become a complete rulebook, so specs grow only
  where a change was planned. A change can only modify or remove requirements
  already in a spec, so the first change in an area with no spec starts with a
  *baseline*: its own change, no code, that writes down what exists and checks
  each rule against the code and tests. A baseline can also be written on its
  own, to fill in areas. Once an area has a spec, its rules live only there and
  its entry here keeps the why, the dates and who decided, plus a pointer and a
  dated line for each later change: rules in one place for the same reader. The
  README keeps its own account, written for users. The state mapping tables
  below move into the adapters' specs at their baselines. Still open, to settle
  at the first baseline: what a baseline does when the code and this file
  disagree, and how areas split into specs.

## Architecture

```
                                                                                             ┌ BusyBarHead: layout → sink ─(HTTP)─> bar
Claude Code hooks ─> agentbar-hook ──────┬(unix socket)─> daemon: adapter → registry → Frame ┤
OpenCode events ─> agentbar.ts plugin ───┘                                                   └ NotchHead: snapshot ─> NSPanel by the notch
```

| File | Role |
| --- | --- |
| `src/agentbar/hook.py` | Forwarder run by every hook. Stdlib only, prints nothing, always exits 0. Sends top-level scalar fields, plus each top-level list's length as `<key>_len`. `--resolve-pid` finds the harness PID (nearest non-shell ancestor, one `ps` call). |
| `src/agentbar/opencode_plugin.ts` | OpenCode server plugin, installed as `~/.config/opencode/plugins/agentbar.ts`. Dependency-free, never throws. Subscribes to the event types it needs, resolves each session's root and subagent (child session) with `ctx.session.get` plus a cache, and sends one JSON line per event to the socket. Model steps' tokens go as separate `usage` messages, with the total in `tokens` and the breakdown in `kinds` (`input`, `output`, `reasoning`, `cache_read`, `cache_write`). Every message carries the OpenCode `event_id`. Its `title` session hook sends `session.title.generating` as each auto-title starts, and returns at once. |
| `src/agentbar/adapters/` | Per-harness `normalize(payload, ts, pid) -> AgentEvent`: `claude_code.py`, `opencode.py`. Register new ones in `__init__.py`. |
| `src/agentbar/model.py` | `AgentState` (its int value is tile priority), `AgentEvent`, `Session`, `Agent` (a subagent inside a session). `Session.top_state` is the most active state of the session and its agents. |
| `src/agentbar/registry.py` | Applies events; ignores out-of-order state events; decays DONE→IDLE; drops sessions whose PID died (TTL if no PID is known). Events with an `agent_id` change that agent only, never the session's state. A `renamed` event sets the title unless a `title_pending` event (OpenCode's auto-title) came less than `AUTO_TITLE_WINDOW_S` (5 min) before it. |
| `src/agentbar/layout.py` | Pure function: sessions → draw-element dicts. `initials()` builds labels. Each element's `z_index` is its id. Element ids are `100*(slot+1)` plus an offset: `+0` bar, `+1` label, `+2`/`+3` end caps and `+4` bouncing segment while working, `+5` project icon (instead of the `+1` label), `+10`… agent squares, `+20`… each working agent's bright pixel. |
| `src/agentbar/sink.py` | `BusyBarSink`: sends only changed elements; on 409 clears its tiles and retries every `busy_retry_s`. `LogSink` is used for `--dry-run`. |
| `src/agentbar/version.py` | `source_version()`: `git describe --tags --dirty --always` of the checkout an editable install runs from (None for a wheel install, or a venv inside some other repo); `describe()`; `status_lines()` for `agentbar status`, including the warning when the daemon runs older code. |
| `scripts/release.py` | Cuts a release (see Releasing). Stdlib only; runs `git`, `uv` and `gh` through one `run` function, which the tests replace. |
| `src/agentbar/update.py` | `agentbar update`: reads the releases from the GitHub API (no sign-in), shows the notes of each newer one (and warns on a Breaking section), runs `uv tool install --reinstall <wheel>`, then the *new* `agentbar install` (this process holds the old code). Refuses an editable install. Checked 2026-12-07 that `uv` can replace the tool environment the command runs from. |
| `src/agentbar/names.py` | `RememberedNames`: names you gave OpenCode sessions, in `opencode-names.json` in the state dir, so a restarted daemon restores them (`Daemon._opencode_name`). Saved after a rename the registry kept (never an auto-title), forgotten on END, on a cleared name, or after `MAX_AGE_S` (30 days). |
| `src/agentbar/daemon.py` | asyncio Unix-socket server and render loop (1 Hz; 2 Hz while blinking; also wakes on each shimmer frame). Each tick builds one `Frame` and shows it on every head (`asyncio.gather`), then sleeps until the earliest animation period any head asks for. Full redraw every `refresh_s`. `run(install_signals=False)` when AppKit owns the main thread. Drops messages whose `event_id` it saw lately (`RecentIds`): OpenCode may load the plugin in several locations. `_update_usage()` counts today's tokens into `self.usage`; the tokens built-in calls it, and `_count_tokens` does when only the notch head needs them, so they never count twice. Each head has a `HeadRunner`: the loop offers it the frame and moves on; the head shows frames one at a time, newest first, so a slow head (the bar's HTTP draws, up to its 2 s timeout) can't freeze another's animation (seen live 2026-12-06: the notch held one frame 2.35 s), and a head that raises is logged, not fatal. |
| `src/agentbar/heads.py` | `Frame` (sessions, wall clock, blink and shimmer phase, plugin drawing and status, the bar's status, demo flag), the `Head` protocol, and `BusyBarHead` (`layout.render` + plugin elements → sink; asks for blink, shimmer and pulse frames). |
| `src/agentbar/notch.py` | Pure, no AppKit. The snapshot: `Frame` → immutable `Snapshot` (title items, session rows with subagents, plugin line, bar line, usage), `title_runs()` (the title as glyph / label / `+N` runs, with or without labels), `menu_lines()` for the dropdown (ages computed when it opens) and `usage_line()` for the `Tokens today` line and its submenu (`MenuLine.submenu`). The geometry: `fit()` (runs that fit `max_width`, given a measure function), `ear_frame()` (the window's frame from the notch's geometry and both ears' text widths), `text_x()` / `left_text_x()`, `left_text()`, the shape constants. `NotchHead` publishes a snapshot only when it changes and asks for blink frames only; its status adds the display it's on. `SPIN` holds the working glyph's quarter turns; `TitleItem.turn` picks one. |
| `src/agentbar/notch_app.py` | AppKit (PyObjC). Drawing helpers: `state_color`, `runs_string` (runs → attributed string), `glyph_image`, `fill_menu` / `add_lines` (the dropdown as an `NSMenu`, submenus included; session rows carry a coloured glyph image so plain titles keep system colours). `NotchApp`: the panel and its `_EarView` (draws the black shape and the text, pops up the dropdown on click); `notch_screen()` finds the display with a notch; `locate()` turns its auxiliary areas into a `Notch`. `run(daemon, ui)`: accessory activation policy (no Dock icon), the UI's `install()`, an App Nap opt-out (`beginActivityWithOptions`), the daemon on a worker thread, SIGINT/SIGTERM via `signal.signal` plus a 0.25 s timer so Python gets to run them, and `NSApp.stop` + a posted event to return once the daemon ends. |
| `src/agentbar/install.py` | Claude Code: idempotently merges hooks into `~/.claude/settings.json` (backs it up first; leaves non-agentbar hooks alone). OpenCode: writes the plugin file (refuses to overwrite a file without the `agentbar-opencode-plugin` marker). `install` picks the harnesses it finds (`--harness` to choose). Installs the launchd agent `com.agentbar.daemon`. Skills: `install_skills()` / `uninstall_skills()`; `restart_agent()` kickstarts the launchd agent (for `agentbar icon set`). |
| `src/agentbar/icons.py` | `agentbar icon`: `mask()` checks a mask with `config.parse_icon`; `preview()` draws it on a tile in the terminal, placed as `layout.py` places it; `set_icon()` / `remove_icon()` edit the config's text, changing only that folder's `[projects."…"]` table (found by parsing each header with `tomllib`, so any quoting works; comments before the next table stay with it); `write_config()` loads the result with `config.load` before backing up and replacing the file. `set_project()` / `remove_project()` handle a folder's icon and emoji together: setting or removing one keeps the other, and the table goes once both are gone. |
| `src/agentbar/skills/agentbar-icon/SKILL.md` | The skill `agentbar install` copies out. Keep the `agentbar-skill` marker in it: the installer only replaces or removes a skill folder that has it. |
| `src/agentbar/plugin.py` | Pure: plugin command output (text or JSON elements) → elements positioned in the plugin area, ids and `z_index` from 900, clipped and checked; `error_mark()` for failures. The daemon runs the command (`/bin/sh -c`, own process group, killed on timeout) and merges the result into every render. A plugin may also give a short notch text (`Frame.plugin_notch`, the notch's left ear); only `tokens_notch()` does. |
| `src/agentbar/usage.py` | `TokenCounter`: today's tokens (input + output + cache writes + cache reads) from Claude Code's transcripts in `~/.claude/projects`, subagents included. Each message is counted once by `message.id`: one response is split over several entries that repeat its usage (894 entries, 364 messages in one transcript), and forks copy messages. It skips files untouched since midnight, reads only new bytes, and keeps a partly written line for the next pass. `OpenCodeTokens`: today's OpenCode tokens (input + output + reasoning + cache reads and writes, compactions included), added up from the plugin's `usage` messages and kept in `~/.local/state/agentbar/opencode-tokens.json` across daemon restarts. Steps that ran while the daemon was down are missed. Both count by kind (`Tokens`: input, output, cache writes, cache reads, plus `other` for OpenCode tokens sent without `kinds` by a plugin from before the breakdown); OpenCode reasoning counts as output, as Claude Code's thinking does. `UsageSummary` holds both harnesses' `Tokens` for the dropdown (`Frame.usage`). `compact()` formats counts for the bar and the menu. |
| `src/agentbar/demo.py` | Scripted demo scenes (`states`, `agents`) as timed steps of real `AgentEvent`s. `agentbar demo` asks the daemon to play them into a separate registry that it renders instead of the real one, then restores the real tiles (also on Ctrl-C). |
| `src/agentbar/config.py` | Loads `~/.config/agentbar/config.toml` (all keys optional), including `[output] heads` (`check_heads`: known names, non-empty, `notch` only on macOS; `menubar` and a `[menubar]` table are refused with `REMOVED_MENUBAR`) and `[notch]`. Env overrides: `AGENTBAR_CONFIG`, `AGENTBAR_SOCKET`. |

## Claude Code state mapping

| Hook event | State |
| --- | --- |
| `SessionStart` (startup/resume/clear) | IDLE |
| `SessionStart` (compact) | no change |
| `UserPromptSubmit` | WORKING |
| `PreToolUse` | WORKING |
| `PreToolUse` with `AskUserQuestion` | NEEDS_INPUT |
| `PostToolUse`, `PostToolUseFailure` | WORKING |
| `PermissionRequest` | NEEDS_INPUT |
| `Notification` (`permission_prompt`, `elicitation_dialog`) | NEEDS_INPUT |
| `Notification` (`idle_prompt` and other types) | ignored on purpose |
| `Stop` | DONE; also clears agents when `background_tasks` is empty |
| `SessionEnd` | session removed |
| `SubagentStart` | agent added, WORKING |
| `SubagentStop` | agent removed |

Hooks fired inside a subagent carry `agent_id` and keep the mapping above,
but change that agent's square instead of the session's state. Without this, a
background agent's tool calls flipped a finished session back to WORKING.
`SubagentStop` also fires for Claude Code's internal agents (prompt
suggestions, `/btw`) with an empty `agent_id`; those are ignored.

PIDs are only resolved on `SessionStart` and `UserPromptSubmit`, so the `ps`
cost isn't paid on every tool call.

`session_title` also arrives only on `SessionStart` and `UserPromptSubmit`,
and only for sessions with a custom name. The registry keeps the last title it
saw, so a `/rename` shows on the tile after the next prompt.

## OpenCode state mapping

Event names are from the OpenCode 2.4.3 API schema (`/openapi.json`,
`V2Event`). The plugin sends `session_id` = root session, `agent_id` = the child
session directly under the root (OpenCode subagents are child sessions), and
`origin_id` = the session the event came from.

| Event | State |
| --- | --- |
| `session.created` (root) | IDLE (hidden until it does something) |
| `session.created` (child) | no change; the square appears once it runs |
| `session.execution.started`, `session.tool.called`, `session.step.ended` / `step.failed` | WORKING |
| `permission.asked`, `form.created` (question tool) | NEEDS_INPUT |
| `permission.replied`, `form.replied`, `form.cancelled` | WORKING |
| `session.execution.succeeded` / `failed` / `interrupted` | DONE; a subagent's square ends |
| `session.execution.interrupted` with reason `superseded` | no change (a new execution follows) |
| `session.deleted`, `session.archived` | session removed; a subagent's square ends |
| `session.title.generating` (sent by the plugin's `title` hook) | the next rename within 5 minutes is OpenCode's auto-title: ignored |
| `session.renamed` | the session's title (and label), unless it's that auto-title; subagents' renames ignored |
| `session.moved` | no state change; carries the new folder (`location` + `subpath`), which replaces the plugin's cached one, so the label and icon follow the move (missed before 0.2.7) |
| `session.step.ended`, `session.compaction.ended` (and `failed`) | also a `usage` message with the step's tokens |

Events from a grandchild keep the mapping and apply to the square they roll up
to, but only the subagent's own session ends its square. Unlike Claude Code,
Esc is covered: it fires `session.execution.interrupted` (reason `user`).

Sessions live in the shared OpenCode background service, not one process per
session, so there is no PID to watch and closing the TUI doesn't end a
session. An OpenCode tile goes away when the session is deleted or archived,
or `session_ttl_s` after its last event (DONE has decayed to IDLE by then).

The plugin uses only `node:net`, `node:os` and `node:path`, and exports a plain
`{ id, setup }` object, so it needs no `@opencode/plugin` install.

## Device facts (from the official `busylib` ≥2.6)

**Displays**
- Front: 72×16 RGB LED.
- Back: 160×80 OLED, 16 grey levels. Not used yet.

**Connection**
- USB: `10.0.4.20`, no auth on current firmware.
- Wi-Fi: the bar's LAN IP plus an access-key PIN (`token`).
- The bar serves its raw API docs at `http://10.0.4.20/docs`.

**Drawing**
- **One application at a time.** When an app with a different
  `application_name` draws, the firmware deletes every element of the app that
  was showing (`canvas_srv_do_draw` in `applications/services/canvas/canvas.c`
  calls `canvas_element_destroy_multi(canvas, NULL)`). So other apps can't draw
  next to the tiles, and with a plugin configured the bar's home screen never
  shows.
- Besides the types `busylib` models, the draw API takes `"type": "xpmbitmap"`
  with inline XPM2 text in `data` (`api_display.c`,
  `api_display_draw_parse_xpm_element`): up to 32 colours, transparency as
  `c none`, full colour on the front display. The format
  (`applications/debug/unit_tests/xpm_test/xpm_test.c`) is
  `! XPM2\n<w> <h> <ncolors> <cpp>\n. c none\n# c #RRGGBB\n<rows>\n`.
  `busylib`'s `DisplayElements` rejects the type, so `BusyBarSink` sends draws
  that contain one with `api_request` and validates only the other elements.
  Project icons use it (confirmed on the bar, 2026-11-18).
- Draw: `POST /api/display/draw` with `application_name`, `priority` (1–100,
  default 50), optional `led_notification_color`, and `elements`.
- Element types: text, image, animation, countdown, rectangle.
- Text fonts: tiny, small, normal, condensed, bold, large, extra_large, global.
- Clear: `DELETE /api/display/draw`, optionally with `element_ids`. It is
  scoped to `application_name` and leaves other apps' drawings alone.
- Draw calls add to what's on screen.
- Stacking order is each element's `z_index` (higher on top), not its id.
  Without one, the firmware assigns 0, 10, 20… by the element's position
  within that one draw request (`api_display.c`, `default_z_index`). An
  element re-sent alone later can then tie with, and sink under, one drawn
  earlier. agentbar sends `z_index` = id on every element. This was seen on
  the bar, 2026-11-14: the bounce segment vanished under the dark bar, and
  the agent pixel under its square.
- Re-posting an element id updates the existing widget in place (seen on the
  bar, 2026-11-14). A rectangle's `solid` fill sets only the main colour and
  never resets an earlier gradient's direction or end colour
  (`rectangle_widget_set_background` in
  `applications/services/canvas/widgets/rectangle.c`). So a bar that was a
  `gradient_h` keeps fading to the old colour after a `solid` update. Bars
  are therefore always sent as `gradient_h`, `[c, c]` when not shimmering.

**Priority and BUSY timer**
- A lower-priority draw is refused with `409 Not drawn due to low priority`.
- A running BUSY session outranks priority 50; `busylib` uses 91 to draw
  above it.
- Timer state: `GET /api/busy/snapshot` returns the last applied snapshot,
  not live state. `busylib.features.timer_state()` advances it to now.

**Fonts** (from the firmware source, `busy-app/busybar-firmware`)
- `small` is `busy_regular_5`, compiled into the firmware
  (`lib/lvgl_addons/fonts/lv_font_busy_regular_5.c`). Line height 9, baseline
  2: capitals sit on rows 2–6 below the text element's `y`, descenders on
  row 7.
- Advance widths: most lowercase letters and digits 4 px (3 px glyph + 1 px
  gap); `f j r t 1 -` 3 px; `i l` 2 px; `m w` 6 px.
- API font names map to firmware fonts in
  `applications/services/web_server/http_api/api_display.c`: `tiny` →
  `busy_tiny`, `small` → `busy_regular_5`, `normal` → `busy_regular_7`,
  `condensed` → `busy_condensed_7`, `bold` → `busy_bold_7`, `large` →
  `busy_regular_9`, `extra_large` → `busy_bold_10`, `global` →
  `lana_pixel_regular_11`, `superscript` → `busy_superscript_7`.
- `condensed` (the label font, measured from
  `assets/shared/fonts/ttf/busy_condensed_7px.ttf`, which the firmware converts
  at size 16): line height 11, baseline 2. Ascenders and capitals on rows 2–8
  below `y`, x-height rows 4–8, descenders rows 9–10. Lowercase advance 5 px
  (4 px glyph + 1 px gap), digits 5 px, `i j l r -` 4 px, `m v w x` 6 px.
  Capitals are 6 px, too wide for four in a tile. `normal` has the same
  lowercase but 6 px digits.
- A text element with a `width` and no `scroll_rate` is clipped at that width
  (`applications/services/canvas/canvas_widgets.c`); with `scroll_rate` it
  scrolls.

**LED output** (from the firmware source)
- The front display raises each colour channel to the power 2.8 at full
  brightness (2.5 at the lowest) before driving the LEDs
  (`applications/services/front_display/front_display_driver.c`). Dark values
  almost vanish: `#303030` drives about 1% of full output, `#808080` about
  14%, the idle label `#6090A8` about 18% luminance.

**Library quirks**
- `busylib`, and its HTTP client's `httpx2` logger, each log every request
  at INFO. The CLI turns both (and `httpx`) down unless `-v` is passed.

## Status

- Runs on macOS against a real bar (since 2026-11-13), as the launchd agent,
  with live Claude Code sessions. Behaviour on the device is checked with
  `agentbar screen` captures.
- Unit tests for both adapters, plus end-to-end dry runs: real hook payloads →
  daemon → `agentbar status`, and `agentbar demo`.
- `test_hook.py::test_forwards_to_socket` fails on macOS (`AF_UNIX path too
  long`: pytest's temp dir is too deep for a socket path). It passed in the
  Linux container it was written in.
- The OpenCode adapter (2026-11-29) is unit-tested against the event shapes in
  OpenCode 2.4.3's API schema. The plugin itself isn't type-checked (no
  `@opencode/plugin` dependency) and is verified only against a live OpenCode.
- Rendered elements validate against `busylib.types.DisplayElements`.
- Hook forwarder cost: about 31 ms per call in the container. Each tool call
  fires two hooks.
- Notch head (2026-11-29): unit tests for fitting, the frame and the head, plus
  an AppKit layout test on macOS. Run live on Tyler's MacBook Air 15" (notch
  x 645.5–824.5 pt, 32 pt tall): screenshots show the ear in place, blinking,
  with three sessions as glyphs only and two with labels, and the status item
  partly under it. Later the same day: the shape over the whole notch (Tyler
  confirmed no step), `agentbar demo` on it, and the token count (`23M`) in a
  left ear with the tokens plugin. Clicking the ear (the dropdown), fullscreen
  Spaces and display changes haven't been tried yet.
- Menubar head removed (2026-11-30): its shared code moved into `notch.py` /
  `notch_app.py`; the AppKit tests (title string, colours, dropdown items, the
  token submenu) now run against `notch_app` and pass on macOS. Live: the
  daemon restarted on it with the bar and notch heads and drew the notch's
  token ear.

## Verify on device first

1. Re-posting an element with an existing `id` updates it in place
   (confirmed 2026-11-14, see Drawing). Still look for ghosting or
   duplicates when a tile changes state.
2. Tiles hide during a BUSY session (409 path) and come back afterwards.
3. Whether `Stop` fires on an Esc interrupt. If not, the tile stays WORKING
   until the next prompt.
4. Subagent `PermissionRequest` and `Notification` hooks carry `agent_id`,
   and internal agents don't fire `SubagentStart` (no stray squares).
5. On macOS, `--resolve-pid` lands on the Claude Code process. Check the
   `pid` column in `agentbar status`.
6. Whether the bouncing segment reads as motion at 1 s per frame, and the
   bars stay one even colour after it stops (the `gradient_h` workaround).
7. Whether a green 2×2 agent square is visible, and whether the bounce or the spinning pixel
   ghosts or flickers.
8. Whether an idle steel-blue tile is clearly distinct from a done tile next to
   it.
9. Notch: on the real screen the shape and the notch read as one, with no
    step at the notch's corners (a screenshot shows the pixels under the notch,
    so only the eye can tell); LCD black glows slightly next to the notch's true
    black, which no drawing can fix,
    clicking the ear opens the dropdown without activating anything, and the ear
    shows over fullscreen apps and on every Space.
10. Notch: it hides when the lid closes on an external display, and comes back
    when the built-in display returns.
11. OpenCode: whether a plugin instance sees events from every location or only
    its own, and whether duplicates arrive (the daemon drops repeated
    `event_id`s either way).
12. OpenCode: that `session.created` and `ctx.session.get` give a `location`
    and `subpath` that add up to the session's folder (project icons match on
    it), and that the task tool's subagents are child sessions with
    `parentID`.

Checked live 2026-11-30 (OpenCode 2.4.3): the `title` hook runs before the
auto-title's `session.renamed`, so an auto-title leaves the folder label, and
renaming the session (`PATCH /api/session/{id}`) sets it. `opencode run
--title` sets a title at creation, with no rename event; that title isn't
picked up.

## Known gaps / next ideas

- **Parallel-tool race:** a parallel tool's `PostToolUse` can flip
  NEEDS_INPUT back to WORKING while a permission dialog is still open. Only
  partly mitigated by the out-of-order guard.
- **Hook latency:** if it's noticeable, replace the Python forwarder with a
  shell `nc -U` one-liner. The daemon would then need to accept the raw
  payload plus a source line.
- **Session rotation** when sessions outnumber tiles (currently the
  highest-priority states win).
- **Tile placement:** tiles fill the region from the left, so a single
  session sits at x=16–33 with two empty slots to its right.
- **Icon collisions:** two sessions in the same project show the same icon;
  icons get no duplicate digit.
- **Label collisions:** different names with the same initials are told apart
  only by the duplicate digit (`bab1`, `bab2`).
- **Back OLED** for detail: full project name, current tool.
- **`led_notification_color`** for NEEDS_INPUT.
- **More adapters:** Codex, others.
- **Notch width:** the default 175 pt fits 3 labelled sessions (measured:
  typical initials 138, emoji 141, emoji duplicates 155, `bab1 bab2 bab3` 174),
  but not 3 all-wide-letter initials (`mwmw…`, 210). Those drop the initials,
  then the emoji, as before.
- **OpenCode tokens while the daemon is down** are lost. Seeding the day's
  total from the OpenCode API on start would fix it.
- **OpenCode renames while the daemon is down** are missed; the remembered
  name stays until the next rename.
- **OpenCode session lifetime** relies on `session_ttl_s` for sessions that
  are never deleted or archived; a session left alone shows as IDLE until
  then.
- **Prior art:** bsbctl (Go, macOS) has a Codex app with
  activity/approval/question states; BarPilot does Claude plan-usage
  monitoring.

## Commands

```sh
uv tool install --editable .     # install
agentbar install                 # Claude hooks and/or OpenCode plugin (those found) + launchd agent
                                 #   --harness claude|opencode to choose; --no-agent = integrations only
agentbar status                  # tracked sessions, bar reachability
agentbar clear                   # forget done/idle sessions quiet for 5 min (they come back when used)
agentbar update                  # newest release + agentbar install; --check, --version X.Y.Z
agentbar screen --frames 4       # capture the bar's front display through the daemon
agentbar demo                    # scripted demo; --scene states|agents, --loop
agentbar run --dry-run -v        # foreground, no bar (stop the agent or set AGENTBAR_SOCKET)
agentbar run --head notch -v     # foreground, beside the notch (--head is repeatable)
agentbar uninstall               # both harnesses unless --harness is given
agentbar icon preview|set|list|remove   # project icons; see the agentbar-icon skill
agentbar --version               # and the daemon's, in agentbar status
uv run scripts/release.py X.Y.Z  # cut a release (see Releasing); --dry-run for the checks
openspec list --specs            # areas with a spec; openspec show <id> --type spec reads one
uv run pytest
uv run ruff format               # format
uv run ruff check                # lint (--fix to autofix)
```

Logs: `~/Library/Logs/agentbar.log`.

## Releasing

Settled with Tyler, 2026-12-06:

- **Version source:** git tags, through `hatch-vcs` (`dynamic = ["version"]` in
  `pyproject.toml`). There is no version number to edit anywhere. `agentbar.__version__`
  reads the installed version (`importlib.metadata`), `0+unknown` when not installed.
  A build on tag `v0.2.0` is `0.2.0`; after it, `0.2.1.devN+g<commit>`, with `.dYYYYMMDD`
  for a dirty tree.
- **SemVer, `0.x`:** a breaking change bumps the minor version: a config key removed
  or changed in meaning, the plugin protocol or a state file (`opencode-tokens.json`,
  `opencode-names.json`) changed incompatibly, or a removed command. Anything else
  bumps the patch version.
- **Changelog:** every PR adds a line under `## [Unreleased]` in `CHANGELOG.md`,
  under Breaking, Added, Changed or Fixed. A release PR moves them into
  `## [X.Y.Z] - YYYY-MM-DD` and adds the compare link at the bottom.
- **Cutting a release:** after the release PR merges, on an up-to-date `main`, run
  `uv run scripts/release.py X.Y.Z` (`--dry-run` for the checks only). It refuses
  unless it's on a clean `main` that matches `origin/main`, the changelog has a dated
  section with notes, and the tag doesn't exist. It then tags `vX.Y.Z` (annotated),
  builds the wheel and checks its name says `X.Y.Z` before pushing anything (and
  deletes the tag if not), pushes the tag, and runs `gh release create` with the
  wheel and the changelog section as notes.
- **Daily install:** the release wheel (`agentbar update` from 0.2.6; before that
  `uv tool install <release wheel URL>`, then `agentbar install`), not the editable clone, so checking out a branch doesn't
  change what the daemon runs. Installing from `git+…@vX.Y.Z` also gets the right
  version (checked 2026-12-06), but the wheel needs no build.
- **What's running:** `agentbar --version`; the daemon logs its version at start and
  reports it (`version`, and `source`: `git describe` of an editable install's
  checkout as it was at start) in `agentbar status`, which warns when the command is
  newer code than the daemon (`version.status_lines`).
- **Stale copies** (Tyler, 2026-12-06, from 0.2.4): `agentbar install` stamps the
  OpenCode plugin and the skill with its version, in their marker comments
  (`agentbar-opencode-plugin 0.2.4:`). `install.stale_parts()` lists installed copies
  with another version, or none (from 0.2.3 or earlier); `agentbar status`, the
  daemon's log (at start and each `refresh_s`, when the list changes) and the notch's
  dropdown show them, with "run agentbar install".
- Not yet: CI.

## Working conventions

- When interpretations are ambiguous, confirm before acting rather than
  picking one and running with it.
- Keep `hook.py` stdlib-only and fail-silent. It runs on every tool call and
  must never block or break the harness. The same goes for
  `opencode_plugin.ts`: no dependencies beyond `node:` built-ins, every path
  wrapped so it can't throw into OpenCode, and the `agentbar-opencode-plugin`
  marker kept in its first line (the installer looks for it).
- Keep `layout.py` pure; put device I/O in `sink.py`. Likewise keep
  `notch.py` pure and AppKit in `notch_app.py`, imported only when the notch
  head is on, so the bar-only path and the tests run without PyObjC.
- Code is formatted with `ruff format` and must pass `ruff check` (rules in
  `pyproject.toml`).
- No merge commits: merge PRs with squash or rebase, and update branches by
  rebasing onto `main`, never by merging `main` in.
- Tyler authenticates git with SSH. Use `git@github.com:owner/repo.git` URLs
  in instructions and docs, not HTTPS.
- OpenSpec: plan work as an OpenSpec change when you want to think it through
  first; any other PR can stay plain. A PR that would change a requirement in
  `openspec/specs/` has to be a change; never edit a spec's requirements by
  hand. Before changing an area's behaviour, check `openspec list --specs`:
  where the area has a spec, its rules are there, and its Decisions entry here
  holds only the why. Rules for OpenSpec's own steps (baselines, the Decisions
  line at archive) are in `openspec/config.yaml`.
