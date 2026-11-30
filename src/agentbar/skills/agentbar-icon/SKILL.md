---
name: agentbar icon
description: Design a pixel icon for a project's tile on the BUSY Bar (agentbar), preview it, and save it to the agentbar config. Use when the user wants an agentbar / BUSY Bar project icon, or to change or remove one.
---

<!-- agentbar-skill: installed by `agentbar install`; `agentbar uninstall` removes it. -->

# agentbar project icons

agentbar shows each coding-agent session as a tile on a BUSY Bar. A tile is labelled
with 4 letters (initials of the session's name or project folder) unless its project
has an icon: a small one-colour pixel mask drawn in place of the label. You design the
mask; the `agentbar icon` command checks it, previews it, and saves it. **Never edit
`~/.config/agentbar/config.toml` by hand** for this: the command keeps the rest of the
file as it is, backs it up, and refuses an edit that wouldn't load.

If `agentbar` isn't on the PATH, use `~/.local/bin/agentbar`.

## Workflow

1. **Which folder.** Ask, unless the user said. Suggest the current project's root
   (`git rev-parse --show-toplevel`, else the working folder). An icon applies to
   sessions started in that folder or any folder below it, and the deepest configured
   folder wins, so a sub-folder of a repo can have its own icon.
2. **What's there already.** Run `agentbar icon list`. Make the new icon clearly
   different from the others, and mention it if the folder already has one.
3. **What it shows.** Ask what the icon should suggest (the project's logo, a symbol
   for what it does, an initial), unless the user said. Keep it to one idea.
4. **Draw and preview.** Write the mask to a temporary file and run
   `agentbar icon preview <file>` (or pipe it in on stdin). Show the user the preview
   exactly as printed, in a code block, and offer to adjust it. Iterate until they
   like it. Fix any error the command reports; it uses the same check as the daemon.
5. **Save.** Once the user approves, run `agentbar icon set <folder> <file>`. It saves
   the icon, backs up the config, and restarts the agentbar daemon so the tile shows
   it. Report what it printed, including the backup path.

To remove an icon: `agentbar icon remove <folder>` (the tile goes back to its label).

## The mask

- Rows of `#` (lit) and `.` (off). At most **18 wide and 8 tall**. Rows can differ in
  length; shorter ones are padded with `.`.
- Each `#` is one LED on a 72×16 display seen from arm's length. There is one colour,
  no shading: the tile's state colour (green while working or done, steel blue when
  idle, blinking amber when the session needs the user). The shape alone must carry it.
- agentbar centres it on the tile, horizontally and within the label's rows. An even
  width centres exactly; prefer at most 16 wide so it doesn't touch the next tile.

What reads well on the LEDs:

- **Bold, simple silhouettes.** A recognisable outline beats detail. Use most of the
  8 rows: tiny icons get lost.
- **Strokes of 1 or 2 pixels** with at least one off pixel between separate parts, so
  they don't merge into a blob.
- **No dithering or checkerboards**: they read as noise.
- **Not too solid.** A large filled block is just a bright rectangle; outlines and
  cut-outs read better.
- **Symmetry** where the subject allows; it looks deliberate at this size.

Example, a 10×6 robot head:

```
....##....
..######..
.#..##..#.
.########.
..#....#..
...####...
```
