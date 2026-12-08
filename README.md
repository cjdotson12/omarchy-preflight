# Update Preflight

![Update Preflight: know what an Omarchy update will change on your computer, before you run it. The report shows a safe-to-update verdict, download size, restart and undo, and each app the update swaps.](preview.png)

**Know what an Omarchy update will change on your computer, and whether it's safe, before you run it.**

In Omarchy it goes by **Preflight** for short: that's the name in the menu, its notifications and the plugin ID.

When a new Omarchy release is waiting, Preflight downloads it in the background, compares it with this computer, and
sends you one notification: *"Omarchy 4.6 is ready to install. Safe to update. 12 things will look or work
differently; click to see."* Click it, or open **Update → Preflight** in the Omarchy menu.

The first time it runs, Preflight sends one notification, *"Preflight is on"*, and the panel shows a short setup card.
It changes nothing in your settings until you answer it (see [Setup](#setup)).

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

**After every update** (once you've added the after-update check), however you started it (the ⟳ icon, the menu, or
a terminal), Preflight checks that every
plugin you had on is still on and loading without errors, and that your edited files survived. It prints the result in
the update terminal, sends a notification, and if something broke, says what to do about it and offers to restore the snapshot Omarchy
took before the update.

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

### Setup
Preflight writes nothing outside its own plugin and cache folders on its own. The first time you open it, a card
offers two optional extras and says exactly where each one goes:

- **Update → Preflight in the Omarchy menu**: one line, with a comment marking it, in
  `~/.config/omarchy/extensions/omarchy-menu.jsonc`.
- **Check your plugins after every update**: a short script at `~/.config/omarchy/hooks/post-update.d/preflight`,
  which `omarchy update` runs when it finishes. If a file you or another tool made is already at that path,
  Preflight leaves it alone and tells you, rather than replacing it.

**Add both** adds them. **Not now** adds nothing and stops asking. Preflight still checks for updates and notifies
you; you just won't get the after-update check. You can add them later from a terminal:
```
python3 ~/.config/omarchy/plugins/io.github.cjdotson12.preflight/backend/preflight.py install
```

| Piece | What it does |
| --- | --- |
| **Service** | Runs in the shell with no window. Every 6 hours (the same pace as the ⟳ icon) it checks for a pending Omarchy release, builds the report when one appears, and notifies you when the risk changes. Each risk level notifies once. |
| **Panel** | The report window. Opened from the notification, the menu, or a keybinding. |
| **Menu entry** (optional) | **Update → Preflight**, added to `~/.config/omarchy/extensions/omarchy-menu.jsonc` when you choose it. Omarchy's menu adds user entries at the end of a submenu, so it sits below "Time". |
| **Post-update hook** (optional) | `~/.config/omarchy/hooks/post-update.d/preflight`, added when you choose it. `omarchy update` runs it after the new version is in place. |

Both extras are tagged so they can be removed cleanly, and both do nothing once the plugin is gone.

**One limit:** clicking the ⟳ icon still starts the update straight away. A plugin can't put Preflight in front of it
without replacing that widget, so the notification and the menu entry are what get you to look first. If you'd rather
have only one way to update, `omarchy plugin disable omarchy.system-update` removes the icon.

### A keybinding
Add this to `~/.config/hypr/bindings.lua`:
```lua
o.bind("SUPER + ALT + U", "Preflight", "omarchy-shell shell summon io.github.cjdotson12.preflight {}")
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
| PgUp / PgDn | Scroll the details |
| Tab | Switch between the next update and the last one (after an update) |
| R | Check again |
| U | Update now (runs `omarchy update` in a terminal, which still asks before it starts) |
| Esc | Close |

From scripts: `omarchy-shell shell summon io.github.cjdotson12.preflight '{}'` (add `{"view":"after"}` for the
last update), `omarchy-shell preflight refresh`, `omarchy-shell preflight analyze`.

## Settings
Optional, in `~/.config/omarchy/preflight.json`:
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
- **Downloads** the pending `omarchy` and `omarchy-settings` packages from **your own configured pacman mirror**, or
  reuses pacman's cache, into `~/.cache/omarchy-preflight/`. They are unpacked there and read as text. **Nothing from
  them runs.** It keeps its own copy of the sync databases there too, so it never clashes with the ⟳ icon's check.
- **Reads** your `~/.config/hypr/*.lua`, your plugins in `~/.config/omarchy/plugins/`, `pacman -Qkk` for the two
  Omarchy packages, your DMI model name, the GPU vendor, and the shell's log (for plugin errors after an update).
- **Writes** the menu entry and the hook described above, only after you choose them on the setup card. It also
  keeps copies of any Omarchy files you've edited in `~/.cache/omarchy-preflight/edits/`, and saves the technical
  details switch in `~/.config/omarchy/preflight.json`.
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
```
To remove it, take out the menu entry and the hook first, then the plugin:
```
python3 ~/.config/omarchy/plugins/io.github.cjdotson12.preflight/backend/preflight.py uninstall
omarchy plugin remove io.github.cjdotson12.preflight
```
`uninstall` removes only the hook Preflight wrote, and only if it's unchanged; a hook you edited or replaced stays.
If you skip the first step, the menu entry hides itself and the hook exits immediately, so nothing breaks. Delete
`~/.cache/omarchy-preflight/` and `~/.config/omarchy/preflight.json` any time.

## Development
```
tests/run.sh                                   # everything below
python3 tests/backend_test.py                  # analysis, notifications, before/after, hook and menu install
node tests/model_test.js                       # UI parsing, URL allow-list, views
python3 backend/preflight.py analyze | jq .    # the real thing, against your pending update
```
On an Omarchy machine, `tests/run.sh` also checks the menu file with Omarchy's own menu parser. The backend prints
one JSON object per command: `status`, `analyze`, `report`, `notify`, `welcome`, `begin-update`, `dismiss-verify`,
`install`, `setup-skip`, `uninstall`. `post-update` prints plain text for the update terminal.

Editing the QML doesn't always show up live, because the shell caches compiled plugins (Omarchy issue #6981). Run
`omarchy restart shell` after changing it.

If it's useful to you, please [star the repo](https://github.com/cjdotson12/omarchy-preflight). Stars are how other
Omarchy users find it.

## License
MIT. See [LICENSE](LICENSE).
