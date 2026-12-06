# Preflight for Omarchy

![The Preflight report for the 4.5 → 4.6 update on a ThinkPad](preview.png)

**Know what an Omarchy update will break on your machine before you run it.**

When a new Omarchy release is waiting, Preflight downloads it in the background, compares it with this machine, and
sends you one notification: *"Omarchy 4.6 is ready: 2 of your plugins will break."* Click it, or open **Update →
Preflight** in the Omarchy menu, for the full report:

- **Plugins that will break.** It finds any shell API a plugin uses that the release removes (4.6 dropped
  `ScreenMoveRemap`, for example) and any Omarchy strings it reads that are gone. Clones of built-in plugins that will
  fall behind are flagged too.
- **Shortcut clashes.** It flags a new default that lands on a key you bound yourself (Hyprland fires both), a
  `o.rebind` whose target is gone, and defaults that change.
- **What the update does to this machine.** You see the migrations that will run here, with the ones for other
  hardware filtered out, the apps it replaces, the packages it removes or installs, and which of your plugins call a
  removed program.
- **Your edits that get overwritten.** If you patched a file inside `/usr/share/omarchy`, the update silently puts the
  original back. Preflight finds those edits and **keeps a copy of each one**.
- **New defaults you won't get, core packages** (the kernel, Hyprland, Mesa, Qt: feature releases or plain fixes),
  **open issues** on GitHub for your laptop model and GPU, the **release highlights**, and whether a **snapshot** will
  be taken.

**After every update**, however you started it (the ⟳ icon, the menu, or a terminal), Preflight checks that every
plugin you had on is still on and loading without errors, and that your edited files survived. It prints the result in
the update terminal, sends a notification, and if something broke, offers to restore the snapshot Omarchy took before
the update.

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
| **Service** | Runs in the shell with no window. Every 6 hours (the same pace as the ⟳ icon) it checks for a pending Omarchy release, builds the report when one appears, and notifies you when the risk changes. Each risk level notifies once. |
| **Panel** | The report window. Opened from the notification, the menu, or a keybinding. |
| **Menu entry** | **Update → Preflight**, added to `~/.config/omarchy/extensions/omarchy-menu.jsonc`. Omarchy's menu adds user entries at the end of a submenu, so it sits below "Time". |
| **Post-update hook** | `~/.config/omarchy/hooks/post-update.d/preflight`. `omarchy update` runs it after the new version is in place. |

The service adds the menu entry and the hook the first time it runs. Both are tagged so they can be removed cleanly,
and both do nothing once the plugin is gone.

**One limit:** clicking the ⟳ icon still starts the update straight away. A plugin can't put Preflight in front of it
without replacing that widget, so the notification and the menu entry are what get you to look first. If you'd rather
have only one way to update, `omarchy plugin disable omarchy.system-update` removes the icon.

### A keybinding
Add this to `~/.config/hypr/bindings.lua`:
```lua
o.bind("SUPER + ALT + U", "Preflight", "omarchy-shell shell summon io.github.cjdotson12.preflight {}")
```

## In the report
| Key | Action |
| --- | --- |
| ↑ ↓ / j k | Move between sections |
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
{"checkHours": 6, "autoAnalyze": true, "githubLookups": true}
```
| Setting | Default | |
| --- | --- | --- |
| `checkHours` | 6 | How often to look for updates (`checkupdates`, which needs no root) |
| `autoAnalyze` | true | Download the pending `omarchy` and `omarchy-settings` packages (about 20 MB) and build the report as soon as a release appears |
| `githubLookups` | true | Fetch release notes and open issues from GitHub. Set to false to use only your own pacman mirror |

## What it reads, writes and sends
- **Downloads** the pending `omarchy` and `omarchy-settings` packages from **your own configured pacman mirror**, or
  reuses pacman's cache, into `~/.cache/omarchy-preflight/`. They are unpacked there and read as text. **Nothing from
  them runs.** It keeps its own copy of the sync databases there too, so it never clashes with the ⟳ icon's check.
- **Reads** your `~/.config/hypr/*.lua`, your plugins in `~/.config/omarchy/plugins/`, `pacman -Qkk` for the two
  Omarchy packages, your DMI model name, the GPU vendor, and the shell's log (for plugin errors after an update).
- **Writes** the menu entry and the hook described above, plus copies of any Omarchy files you've edited, into
  `~/.cache/omarchy-preflight/edits/`.
- **Sends**, when GitHub lookups are on, anonymous requests to `api.github.com`: the releases list and up to four
  issue searches containing your laptop's model family (e.g. "ThinkPad X1 Carbon 7th") and GPU vendor. No account or
  token is used.

Restoring a snapshot is never automatic. The button opens Omarchy's own snapshot picker in a terminal, where you
choose and confirm.

## Requirements
- Omarchy 4.5 or later, with the Quattro shell
- `pacman-contrib` (for `checkupdates`) and `python`. Both ship with Omarchy.

## Update and remove
```
omarchy plugin update io.github.cjdotson12.preflight
```
To remove it, take out the menu entry and the hook first, then the plugin:
```
python3 ~/.config/omarchy/plugins/io.github.cjdotson12.preflight/backend/preflight.py uninstall
omarchy plugin remove io.github.cjdotson12.preflight
```
If you skip the first step, the menu entry hides itself and the hook exits immediately, so nothing breaks. Delete
`~/.cache/omarchy-preflight/` any time.

## Development
```
tests/run.sh                                   # everything below
python3 tests/backend_test.py                  # analysis, notifications, before/after, hook and menu install
node tests/model_test.js                       # UI parsing, URL allow-list, views
python3 backend/preflight.py analyze | jq .    # the real thing, against your pending update
```
On an Omarchy machine, `tests/run.sh` also checks the menu file with Omarchy's own menu parser. The backend prints
one JSON object per command: `status`, `analyze`, `report`, `notify`, `begin-update`, `dismiss-verify`, `install`,
`uninstall`. `post-update` prints plain text for the update terminal.

Editing the QML doesn't always show up live, because the shell caches compiled plugins (Omarchy issue #6981). Run
`omarchy restart shell` after changing it.

If it's useful to you, please [star the repo](https://github.com/cjdotson12/omarchy-preflight). Stars are how other
Omarchy users find it.
