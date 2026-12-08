# Changelog

All notable changes to agentbar. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) in its `0.x` form: a breaking change
(a config key removed or changed, the plugin protocol or a state file changed) bumps
the minor version, anything else the patch version. See `AGENTS.md`, Releasing.

Every PR adds a line under **Unreleased**.

## [Unreleased]

## [0.2.7] - 2026-12-08

### Fixed

- Moving an OpenCode session to another folder now moves its tile there too, with that
  folder's label and icon. The OpenCode plugin kept the folder it first saw for as long
  as OpenCode ran (`docs/bugs/opencode-session-move.md`); it now follows
  `session.moved`. Run `agentbar update` (or `agentbar install`) so OpenCode gets the
  new plugin.

## [0.2.6] - 2026-12-07

### Added

- `agentbar update`: installs the newest release from GitHub, after showing the notes of
  every release it brings in (and a warning if any has breaking changes), then runs the
  new `agentbar install` so the OpenCode plugin, the skill and the daemon update too.
  `--check` only reports; `--version X.Y.Z` installs that release (also to go back).
  An editable clone is refused: it updates with `git pull`.

## [0.2.5] - 2026-12-06

### Added

- Clear inactive sessions from the bar and the notch: `agentbar clear`, or "Clear N
  inactive sessions" at the end of the notch's dropdown (shown only when there is
  something to clear). Inactive means done or idle, with no working subagent, and no
  event for 5 minutes (`[timing] inactive_after_s`). Working and needs-input sessions
  are never cleared. A cleared session comes back the next time it does anything.

## [0.2.4] - 2026-12-06

### Added

- A warning when the installed OpenCode plugin or `agentbar-icon` skill is from another
  agentbar version: they're copies, so updating agentbar doesn't update them. It shows
  in `agentbar status`, the daemon's log and the notch's dropdown, and says to run
  `agentbar install`. `agentbar install` now stamps each copy with its version; copies
  installed by 0.2.3 or earlier have none, so they're reported once, until the next
  `agentbar install`.

## [0.2.3] - 2026-12-06

### Fixed

- Today's token count no longer counts OpenCode's Claude usage twice. OpenCode runs
  Claude models through Claude Code's engine, which writes Claude Code transcripts too
  (marked `entrypoint: "opencode"`); the OpenCode plugin already counts those steps.
  The total had roughly doubled (392M shown, 195M used).

## [0.2.2] - 2026-12-06

### Changed

- The notch's default `max_width` is 175 pt (was 110), so 3 sessions keep their labels,
  as on the bar. It covers more of the menu bar items right of the notch; set
  `[notch] max_width` to change it.

## [0.2.1] - 2026-12-06

### Fixed

- `agentbar install` over a running daemon failed with `launchctl bootstrap failed: 5:
  Input/output error`: it loaded the new agent while launchd was still removing the old
  one (2 to 3.5 s after `bootout` returns). It now waits until the old one is gone, and
  retries the load a few times.

## [0.2.0] - 2026-12-06

### Breaking

- The menubar head is gone (#13). A config with `"menubar"` in `[output] heads`, or a
  `[menubar]` table, now fails to load with a message saying so; use `"notch"`. Macs
  without a notch, and external displays, have no on-screen head now.

### Added

- **OpenCode**, alongside Claude Code (#7): a server plugin forwards OpenCode's events.
  Subagents (child sessions) show as squares on their parent's tile. `agentbar
  install` sets up whichever harnesses it finds (`--harness claude|opencode`).
- **The notch head** (#8): sessions as glyphs in a black ear that makes the MacBook
  notch look wider, with today's token count on the other side and a dropdown that
  lists every session. Choose heads with `[output] heads`.
- A working session's glyph on the notch turns (`◐ ◓ ◑ ◒`), as the bar's tiles
  move (#14).
- **Emoji labels on the notch**: from the start of a session's name (`📰 e-ink
  dashboard`, #15) or per project (`[projects."…"] emoji`, #14). When labels don't all
  fit, the emoji are the last to go.
- Names you give OpenCode sessions label them, and survive a daemon restart (#10,
  #15). OpenCode's own auto-titles don't.
- **Project icons** for the bar: a pixel mask in place of the label (`[projects."…"]
  icon`).
- **`agentbar icon`** (preview, set, list, remove) and an **`agentbar-icon` skill**
  that Claude Code and OpenCode both pick up: ask your agent for an icon or emoji (#11).
- **The plugin area** left of the tiles: one command's output, or a built-in **clock**
  or **tokens** count (the default; Claude Code and OpenCode together). The dropdown
  breaks today's tokens down by kind (#9).
- **Subagents** as 2×2 squares on their session's tile: they spin while working, blink
  when they need you, and pulse once when they finish.
- Working tiles show a segment bouncing along the bar; done is a full, still green bar.
- `agentbar demo` (scripted scenes through the daemon) and `agentbar screen` (capture
  the bar).
- `agentbar --version`, and the daemon's version in `agentbar status`, with a warning
  when the daemon runs older code than the command.

### Changed

- The palette: amber for needs input, green for working and done (told apart by
  motion), dim steel blue for idle. No red, which the bar's own BUSY timer uses.
- Tile labels are 4 characters of initials (`busy-agent-bar` → `bab-`), in the bar's
  `condensed` font. Up to 3 sessions; done turns idle after an
  hour.
- A session shows only after its first prompt, tool call or subagent, so Claude Code's
  spare background processes stay off.
- The README is organised around the heads (#12).

### Fixed

- A slow bar draw no longer freezes the notch's animation: each head draws on its own
  (#14).
- Elements stack by `z_index`, so the bounce and the spinning pixel stay on top.

## [0.1.0] - 2026-10-29

- First version: Claude Code hooks, a daemon, and a tile per session on the BUSY Bar's
  front display.

[Unreleased]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.7...HEAD
[0.2.7]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.6...v0.2.7
[0.2.6]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.5...v0.2.6
[0.2.5]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/tmwack/busy-agent-bar/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/tmwack/busy-agent-bar/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/tmwack/busy-agent-bar/releases/tag/v0.1.0
