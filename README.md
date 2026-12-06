# Preflight for Omarchy

![Preflight in the Omarchy bar, checking the 4.5 → 4.6 update on a ThinkPad](preview.png)

**Know what an Omarchy update will break on your machine before you run it.**

When a new Omarchy release is waiting, Preflight downloads it and compares it with this machine. Then it tells you, in
one panel:

- **Plugins that will break.** It finds any shell API a plugin uses that the release removes (4.6 dropped
  `ScreenMoveRemap`, for example) and any Omarchy strings it reads that are gone. Clones of built-in plugins that will
  fall behind are flagged too.
- **Shortcut clashes.** It flags a new default that lands on a key you bound yourself (Hyprland fires both), a
  `o.rebind` whose target is gone, and defaults that change.
- **What the update does to this machine.** You see the migrations that will run here, with the ones for other
  hardware filtered out, the apps it replaces, the packages it removes or installs, and which of your plugins call a
  removed program.
- **Your edits that get overwritten.** If you patched a file inside `/usr/share/omarchy`, the update silently puts the
  original back. Preflight finds those edits first.
- **New defaults you won't get.** It lists config templates that changed for files you keep your own copy of.
- **Core packages.** It separates feature releases of the kernel, Hyprland, Mesa, Qt and similar packages from plain
  fixes.
- **Open issues for your hardware.** These come from the Omarchy GitHub repo, matched to your laptop model and GPU.
- **Release highlights**, and whether a **snapshot** will be taken so you can roll back.

Then press **Update now**. When the update finishes, Preflight checks that every plugin you had on is still on and
loading without errors.

```
omarchy plugin add https://github.com/cjdotson12/omarchy-preflight.git --enable
```

Plugin ID: `io.github.cjdotson12.preflight`.

## Why
Every Omarchy release changes how some people's desktops work, and the release notes run to 175 lines. 4.5 renumbered
everyone's workspaces. 4.6 removed shell APIs that cloned bars and docks relied on, and replaced Nautilus, imv and
Plymouth. Preflight is the "what does this mean for *me*" step that `omarchy update` doesn't have.

## Usage
The airplane appears in the bar when an update is waiting. Its dot is red when the update would break something here.

| Key | Action |
| --- | --- |
| ↑ ↓ / j k | Move between sections |
| Enter / Space | Open or close a section |
| R | Check again |
| U | Update now (runs `omarchy update` in a terminal, which still asks before it starts) |
| Esc | Close |

Middle-click the icon to check for updates right away. From scripts: `omarchy-shell preflight open|toggle|refresh|analyze`.

Preflight doesn't replace `omarchy update`. It never installs anything, and **Update now** opens the same terminal the
built-in update icon does. You can remove the built-in icon with `omarchy plugin disable omarchy.system-update` if you only
want one.

## Settings
| Setting | Default | |
| --- | --- | --- |
| Check every (hours) | 6 | How often to look for updates (`checkupdates`, which needs no root) |
| Check a new release automatically | on | Downloads the pending `omarchy` and `omarchy-settings` packages (about 20 MB) as soon as a release appears |
| Look up release notes and open issues on GitHub | on | Turn off to stay offline apart from your own pacman mirror |
| Show the icon when up to date | off | |

## What it reads and sends
- Preflight downloads the pending `omarchy` and `omarchy-settings` packages from **your own configured pacman mirror**
  (or reuses pacman's cache) into `~/.cache/omarchy-preflight/`. They are unpacked there and read as text. **Nothing
  from them runs.**
- It reads your `~/.config/hypr/*.lua`, your plugins in `~/.config/omarchy/plugins/`, `pacman -Qkk` for the two
  Omarchy packages, your DMI model name, and the GPU vendor.
- When GitHub lookups are on, it sends anonymous requests to `api.github.com`: the releases list and up to four issue
  searches containing your laptop's model family (e.g. "ThinkPad X1 Carbon 7th") and GPU vendor. No account or token
  is used.
- It keeps the last two unpacked releases. Delete `~/.cache/omarchy-preflight/` any time.

## Requirements
- Omarchy 4.x with the Quattro shell
- `pacman-contrib` (for `checkupdates`) and `python`. Both ship with Omarchy.

## Update and remove
```
omarchy plugin update io.github.cjdotson12.preflight
omarchy plugin remove io.github.cjdotson12.preflight
```

## Development
```
python3 tests/backend_test.py      # analysis checks on synthetic Omarchy trees
node tests/model_test.js           # UI parsing, URL allow-list, bar state
python3 backend/preflight.py analyze | jq .   # the real thing, against your pending update
```
The backend prints one JSON object per command (`status`, `analyze`, `report`, `begin-update`, `dismiss-verify`).

If it's useful to you, please [star the repo](https://github.com/cjdotson12/omarchy-preflight). Stars are how other
Omarchy users find it.
