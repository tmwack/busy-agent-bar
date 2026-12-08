# Moving an OpenCode session leaves its BUSY Bar icon tied to the old folder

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
