# Update Preflight

![Update Preflight: know what an Omarchy update will change on your computer, before you run it. The report shows a safe-to-update verdict, download size, restart and undo, and each app the update swaps.](preview.png)

**Know what an Omarchy update will change on your computer, and whether it's safe, before you run it.**

In Omarchy it goes by **Preflight** for short: that's the name on its notifications and in the plugin ID.

When a new Omarchy release is waiting, Preflight downloads it in the background, compares it with this computer, and
sends you one notification: *"Omarchy 4.6 is ready to install. Safe to update. 12 things will look or work
differently; click to see."* Click it to open the report. To open it any time, add a shortcut or menu entry
yourself ([Opening Preflight](#opening-preflight)).

**Preflight only writes inside its own two folders.** It never edits your menu, hooks, shortcuts or settings
files (see [What it reads, writes and sends](#what-it-reads-writes-and-sends)).

The report opens on an **Overview** that answers the three questions everyone has, at a glance:
- **Is it safe?** A verdict card, then three tiles: how much it downloads, whether you'll need to restart, and
  whether you can undo it.
- **What do I need to do first?** Numbered steps, each with a command you can copy. Usually it's just
  "Nothing to do".
- **What will be different afterwards?** App swaps drawn as before → after (~~Nautilus~~ → **Files** · file manager),
  then the other changes in a line each.

Every topic on the left then goes deeper. Each one starts with a sentence saying what it checks, and each finding
says what it means and **what to do**, even when the answer is "nothing". Press **T** (or *Show technical details*)
to add file paths, versions, package names and Omarchy's exact change notes under each finding.

What it checks:
- **Your plugins.** Does any use a part of the Omarchy shell this release removes? (4.6 dropped `ScreenMoveRemap`.)
- **Keyboard shortcuts.** Does a new default land on a key you set yourself? Does a shortcut you use go away?
- **What changes on this computer.** The scripts the update runs here, with ones for other hardware filtered out:
  apps it replaces, programs it removes (with the command to get them back), and quieter tuning grouped and
  summarized.
- **Changes to Omarchy's own files.** If something changed a file in `/usr/share/omarchy`, the update undoes it.
  Preflight keeps a copy. Files that Omarchy's own installer rewrote are ignored, so you're not warned about a
  change you never made.
- **Your settings files.** Which of your `~/.config` files have newer defaults you can take
  (`omarchy refresh config …`), and which keep your edits.
- **System updates** (kernel, Hyprland, graphics drivers, in a table saying what each one does), **known problems**
  reported on GitHub for this release (and, if you choose, for your computer model), **what's new**, and the
  **safety net** (the snapshot).

**After every update**, however you started it (the ⟳ icon, the menu, or a terminal), Preflight checks that every
plugin you had on is still on and loading without errors, and that your edited files survived. The shell restarts
partway through an update; Preflight waits until the update has finished, checks once, and sends one notification.
If something broke, it says what to do about it and offers to restore the snapshot Omarchy took before the update.

```
omarchy plugin add https://github.com/cjdotson12/omarchy-preflight.git --enable
```

Plugin ID: `io.github.cjdotson12.preflight`.

## Why
Every Omarchy release changes how some people's desktops work, and the release notes run to 175 lines. 4.5 renumbered
everyone's workspaces. 4.6 removed shell APIs that cloned bars and docks relied on, replaced Nautilus, imv, Plymouth
and SDDM, deleted 22 `omarchy-*` commands, and runs about 200 new migrations. Preflight is the "what does this mean for
*me*" step that `omarchy update` doesn't have.

## How it fits into Omarchy
Preflight adds nothing to the bar. Omarchy's own ⟳ update icon stays where it is.

| Piece | What it does |
| --- | --- |
| **Service** | Runs in the shell with no window. Every 6 hours (the same pace as the ⟳ icon) it checks for a pending Omarchy release, builds the report when one appears, and notifies you when the risk changes. After an update it waits for the update to finish, checks your plugins, and notifies you once. |
| **Panel** | The report window. Opened from its notifications, or a shortcut or menu entry you add. |

**One limit:** clicking the ⟳ icon still starts the update straight away. A plugin can't put Preflight in front of it
without replacing that widget, so the "ready to install" notification is what gets you to look first. If you'd rather
have only one way to update, `omarchy plugin disable omarchy.system-update` removes the icon.

### Opening Preflight
Its notifications open it. To open it any time, add one of these yourself. Preflight doesn't edit these files, so
they stay entirely yours. The first time you open the panel, a card shows the shortcut line with a copy button.

**A shortcut** (Super + Alt + U). Paste at the end of `~/.config/hypr/bindings.lua`
(open it with `omarchy launch editor ~/.config/hypr/bindings.lua`):
```lua
o.bind("SUPER + ALT + U", "Preflight", "omarchy-shell shell summon io.github.cjdotson12.preflight {}")
```

**Update → Preflight in the Omarchy menu.** Paste inside the outer `{ }` of
`~/.config/omarchy/extensions/omarchy-menu.jsonc`, after the last entry (add a comma after that entry if it has none).
Omarchy adds it at the end of the Update submenu:
```jsonc
"update.preflight": {"icon":"󰗕","label":"Preflight","description":"See what the next update changes here","action":"omarchy-shell shell summon io.github.cjdotson12.preflight {}"},
```

**The after-update check printed in the update terminal** (optional; the notification already tells you). Install
the hook that ships with the plugin using Omarchy's own command:
```
omarchy hook install post-update ~/.config/omarchy/plugins/io.github.cjdotson12.preflight/extras/preflight
```

## In the report
The icons mean the same everywhere: a red circle means do this before you update, a triangle means you'll notice
this afterwards, an ⓘ means good to know, and a ✓ means checked and fine. The topic list is grouped under those
same names, so the key is always on screen.

Findings are drawn, not just written: app swaps as *Nautilus → Files*, shortcuts as key caps, and programs, settings
files and system parts as chips or a small table. Anything that asks something of you stays open with a **What to
do** box. The rest says *Nothing to do* and folds its explanation away; click it to open, or press **T** to open
everything along with the technical details.

| Key | Action |
| --- | --- |
| ↑ ↓ / j k | Move between Overview and the topics |
| T | Show or hide technical details (remembered) |
| PgUp / PgDn | Scroll the details one screen at a time |
| Home / End | Jump to the top or bottom of the details |
| Tab | Switch between the next update and the last one (after an update) |
| R | Check again |
| U | Update now (runs `omarchy update` in a terminal, which still asks before it starts) |
| Esc | Close |

From scripts: `omarchy-shell shell summon io.github.cjdotson12.preflight '{}'` (add `{"view":"after"}` for the
last update), `omarchy-shell preflight refresh`, `omarchy-shell preflight analyze`.

## Settings
The panel's switches (**T** for technical details, **Include my computer** on the Known problems page) are saved in
Preflight's own `~/.local/state/omarchy-preflight/settings.json`. You can also set defaults yourself in
`~/.config/omarchy/preflight.json`, which Preflight reads and never writes:
```json
{"checkHours": 6, "autoAnalyze": true, "githubLookups": true, "hardwareLookups": false, "showTechnical": false}
```
| Setting | Default | |
| --- | --- | --- |
| `checkHours` | 6 | How often to look for updates (`checkupdates`, which needs no root) |
| `autoAnalyze` | true | Download the pending `omarchy` and `omarchy-settings` packages (about 20 MB) and build the report as soon as a release appears |
| `githubLookups` | true | Fetch release notes and open issues from GitHub. Set to false to use only your own pacman mirror |
| `hardwareLookups` | false | Also search GitHub issues for your computer's model family, GPU vendor (NVIDIA) or CPU type (aarch64). The Known problems page shows the exact values and has a button to turn this on or off |
| `showTechnical` | false | Start with technical details showing. The panel's T key changes it |

## What it reads, writes and sends
- **Writes** only inside its own two folders, and the code refuses any other path:
  - `~/.cache/omarchy-preflight/`: downloaded packages, reports, its own copy of the sync databases, and copies of
    any Omarchy files you've edited (so an update that replaces one loses nothing).
  - `~/.local/state/omarchy-preflight/`: the panel's switches and whether you've seen the first-run card.

  Each file is written in full and then swapped in, so nothing ever reads half of one. It never edits your menu,
  hooks, shortcuts or settings files.
- **Downloads** the pending `omarchy` and `omarchy-settings` packages from **your own configured pacman mirror**, or
  reuses pacman's cache. They are unpacked into the cache and read as text. **Nothing from them runs.** Its own copy
  of the sync databases means it never clashes with the ⟳ icon's check.
- **Reads** your `~/.config/hypr/*.lua`, your plugins in `~/.config/omarchy/plugins/`, `pacman -Qkk` for the two
  Omarchy packages, your DMI model name, the GPU vendor, and the shell's log (for plugin errors after an update).
- **Runs**, only when you press a button: **Update now** opens a terminal running `omarchy update`, which asks before
  it starts. **Restore snapshot…** opens Omarchy's snapshot picker in a terminal, where you choose and confirm.
- **Sends**, when GitHub lookups are on, anonymous requests to `api.github.com`: the releases list and one issue
  search for regressions in the new version (`in:title "4.6" regression`). Nothing about your computer is in them.
  Only if you turn on `hardwareLookups` (the **Include my computer** button on the Known problems page, which lists
  the exact values first) do up to three more searches add your model family (e.g. "ThinkPad X1 Carbon 7th"), GPU
  vendor or CPU type. No account or token is used.

## Requirements
- Omarchy 4.5 or later, with the Quattro shell
- `pacman-contrib` (for `checkupdates`) and `python` (standard library only). Both ship with Omarchy. Nothing else is
  installed.

## Update and remove
```
omarchy plugin update io.github.cjdotson12.preflight
omarchy plugin remove io.github.cjdotson12.preflight
```
Removing the plugin removes everything it installed. Delete `~/.cache/omarchy-preflight/` and
`~/.local/state/omarchy-preflight/` too if you like. If you added a shortcut, menu entry or hook yourself, take those
lines or files out the same way you added them. Left in place, they do nothing once the plugin is gone: the
optional hook exits straight away.

**Upgrading from 0.3 or earlier:** those versions could add the menu entry and hook for you. They keep working, and
Preflight no longer touches them. To remove them yourself: delete `~/.config/omarchy/hooks/post-update.d/preflight`,
and in `~/.config/omarchy/extensions/omarchy-menu.jsonc` delete each `// added by Preflight` line and the line after it.

## Development
```
tests/run.sh                                   # everything below
python3 tests/backend_test.py                  # analysis, notifications, before/after, writes stay in its folders
node tests/model_test.js                       # UI parsing, URL allow-list, views
python3 backend/preflight.py analyze | jq .    # the real thing, against your pending update
```
On an Omarchy machine, `tests/run.sh` also checks the README's menu line with Omarchy's own menu parser. The backend
prints one JSON object per command: `status`, `analyze`, `report`, `notify`, `welcome`, `intro-seen`, `begin-update`,
`dismiss-verify`, `set`. `post-update` prints plain text for the update terminal. The backend test also runs every
command against a throwaway home folder and checks that nothing outside Preflight's two folders changed.

Editing the QML doesn't always show up live, because the shell caches compiled plugins (Omarchy issue #6981). Run
`omarchy restart shell` after changing it.

If it's useful to you, please [star the repo](https://github.com/cjdotson12/omarchy-preflight). Stars are how other
Omarchy users find it.

## License
MIT. See [LICENSE](LICENSE).
