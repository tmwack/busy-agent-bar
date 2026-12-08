# Moving an OpenCode session leaves its BUSY Bar icon tied to the old folder

**Status: fixed in 0.2.7.**

**Observed on 2026-12-07 with agentbar 0.2.6 on macOS.** After the `📬 Delivery + Availability Mapping` session moved, OpenCode and agentbar reported different folders for the same session:

| Source | Folder after the move |
| --- | --- |
| OpenCode (`GET /api/session`, `location.directory`) | `~/src/llm-project-specific/merchant-availability-delivery` |
| `agentbar status` | `~` |

`agentbar icon list` showed a truck icon for the destination folder. The BUSY Bar tile did not pick it up.

## Reproduce

1. Configure a BUSY Bar icon for a project folder. Start an OpenCode session outside that folder and send a prompt so agentbar tracks it.
2. Move that same session into the project folder using [OpenCode’s move-session operation](https://opencode.ai/docs/build/api#tag-session). Confirm its new `location.directory` in OpenCode.
3. Send another prompt in the moved session and check `agentbar status` and its BUSY Bar tile.

**Expected:** The existing session shows the destination folder in `agentbar status` and uses that folder’s icon. **Actual:** The old folder persists, so the destination icon never matches.

## Cause

The [OpenCode plugin’s event subscriptions](../../src/agentbar/opencode_plugin.ts#L24-L44) omit `session.moved`. Its [session lookup](../../src/agentbar/opencode_plugin.ts#L123-L133) returns the cached directory, and the [event forwarder](../../src/agentbar/opencode_plugin.ts#L176-L184) prefers that value over the event’s location. Later activity therefore keeps sending the old directory to the daemon. The [icon matcher](../../src/agentbar/layout.py#L77-L89) uses that directory to select a project icon.

## Fix (0.2.7)

The plugin subscribes to `session.moved`. On one, it replaces the session's cached
folder with the event's `location.directory` plus `subpath` (or forgets the entry, so the
next lookup asks OpenCode), and forwards the event, whose new folder the daemon applies
right away (`session.moved` maps to a touch, and the registry takes any new `cwd`).

Reproduced on 2026-12-07 with 0.2.6: a session started in `move-a` and moved to `move-b`
stayed on `move-a` in `agentbar status` after another prompt, while OpenCode reported
`move-b`. With the fixed plugin under Bun, every message after a move carries the new
folder, a move into a sub-folder included (`/w/proj/sub`). Tests:
`test_a_moved_session_takes_its_new_folders_icon` in `tests/test_opencode.py`.
