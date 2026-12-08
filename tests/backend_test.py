#!/usr/bin/env python3
"""Backend tests on synthetic Omarchy trees: python3 tests/backend_test.py

Builds an "installed" and a "next release" tree plus a fake ~/.config, then checks that each
analysis finds what it should. Needs no network, root, or real update.
"""
import json
import os
import re
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="preflight-test-")
OLD = os.path.join(TMP, "old", "usr", "share", "omarchy")
NEW = os.path.join(TMP, "new", "usr", "share", "omarchy")
PLUGINS = os.path.join(TMP, "config", "omarchy", "plugins")
HYPR = os.path.join(TMP, "config", "hypr")
STATE = os.path.join(TMP, "state", "migrations")

os.environ.update({
    "PREFLIGHT_OMARCHY_PATH": OLD, "PREFLIGHT_CACHE_DIR": os.path.join(TMP, "cache"),
    "PREFLIGHT_PLUGINS_DIR": PLUGINS, "PREFLIGHT_HYPR_DIR": HYPR, "PREFLIGHT_MIGRATION_STATE": STATE,
    "PREFLIGHT_NO_GITHUB": "1", "XDG_CONFIG_HOME": os.path.join(TMP, "config"),
    "PREFLIGHT_STATE_DIR": os.path.join(TMP, "state-preflight"),
})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import preflight as p  # noqa: E402

# Keep the test away from the real shell and pacman.
p.shell_plugin_list = lambda: []
p.installed_version = lambda pkg: {"evince": "48-1", "imv": "5-1"}.get(pkg, "")

fails = 0


def check(name, cond, extra=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(extra)[:300]))
    fails += 0 if cond else 1


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


# ---- installed (old) and next (new) trees ---------------------------------------
UI_OLD = "module qs.Ui\n\nPanel 1.0 Panel.qml\nScreenMoveRemap 1.0 ScreenMoveRemap.qml\nBarIconButton 1.0 BarIconButton.qml\n"
UI_NEW = "module qs.Ui\n\nPanel 1.0 Panel.qml\nBarIconButton 1.0 BarIconButton.qml\nWheelScroll 1.0 WheelScroll.qml\n"
COMMONS = "module qs.Commons\nsingleton Style 1.0 Style.qml\nsingleton I18n 1.0 I18n.qml\n"
for root, ui in ((OLD, UI_OLD), (NEW, UI_NEW)):
    write(os.path.join(root, "shell", "Ui", "qmldir"), ui)
    write(os.path.join(root, "shell", "Commons", "qmldir"), COMMONS)
write(os.path.join(OLD, "default", "i18n", "en", "shell.json"), json.dumps({"power.chargeCycles": "Cycles", "bar.clock": "Clock"}))
write(os.path.join(NEW, "default", "i18n", "en", "shell.json"), json.dumps({"bar.clock": "Clock"}))

write(os.path.join(OLD, "default", "hypr", "bindings", "tiling.lua"), '''
o.bind("SUPER + P", "Pseudo window", hl.dsp.window.pseudo())
o.bind("SUPER + GRAVE", "Toggle Quake console", x)
o.bind("SUPER + M", "Music", "spotify")
local slash = keyboard.key("SLASH")
o.bind("SUPER + " .. slash, "Monitor scaling up", "x")
''')
write(os.path.join(NEW, "default", "hypr", "bindings", "tiling.lua"), '''
-- SUPER + GRAVE is written as a keycode now; it is the same key.
o.bind("SUPER + code:49", "Toggle Quake console", x)
o.bind("SUPER + M", "Minimize to dock", "x")
o.bind("SUPER + K", "Keyboard help", "x")
o.bind("SUPER + " .. keyboard.key("SLASH"), "Monitor scaling up", "x")
for i = 1, 9 do o.bind("SUPER + " .. i, "Workspace " .. i, f(i)) end
''')

# Built-in bar plugin whose source changes between releases (for the clone check).
for root, body in ((OLD, "// v1\n"), (NEW, "// v2\n")):
    d = os.path.join(root, "shell", "plugins", "bar")
    write(os.path.join(d, "manifest.json"), json.dumps({"id": "omarchy.bar", "entryPoints": {"bar": "Bar.qml"}}))
    write(os.path.join(d, "Bar.qml"), body)

write(os.path.join(NEW, "migrations", "100.sh"), 'echo "Replace imv and mpv with Omaview"\nomarchy-pkg-add omaview\nomarchy-pkg-drop imv mpv-mpris\n')
write(os.path.join(NEW, "migrations", "101.sh"), 'echo "Give the ASUS Zenbook A16 (UX3607OA) working speakers"\n')
write(os.path.join(NEW, "migrations", "102.sh"), 'echo "Install CMake for building Omarchy-style apps"\n')
write(os.path.join(NEW, "migrations", "099.sh"), 'echo "Already ran"\n')
os.makedirs(STATE, exist_ok=True)
open(os.path.join(STATE, "099.sh"), "w").close()

# ---- the user's side -------------------------------------------------------------
broken = os.path.join(PLUGINS, "someone.bar")
write(os.path.join(broken, "manifest.json"), json.dumps({"id": "someone.bar", "name": "Fancy Bar"}))
write(os.path.join(broken, "Bar.qml"), '''import QtQuick
import qs.Commons
import qs.Ui
Item {
  ScreenMoveRemap { id: remap }
  Text { text: Commons.I18n.t("power.chargeCycles") }
  // A label that merely mentions ScreenMoveRemap in a comment must not count twice.
}
''')
write(os.path.join(broken, "launch.sh"), "#!/bin/sh\nexec imv \"$1\"\n")
fine = os.path.join(PLUGINS, "someone.fine")
write(os.path.join(fine, "manifest.json"), json.dumps({"id": "someone.fine", "name": "Fine"}))
write(os.path.join(fine, "Panel.qml"), "import QtQuick\nimport qs.Ui\nPanel { BarIconButton {} }\n")
# A Qt type with a similar name must not be mistaken for the removed one.
write(os.path.join(fine, "Other.qml"), "import QtQuick\nItem { property var x: MyScreenMoveRemap {} }\n")

write(os.path.join(HYPR, "bindings.lua"), '''
-- o.bind("SUPER + Q", "commented out", "x")
o.bind("SUPER + K", "Kill window", "hyprctl kill")
o.rebind("SUPER + P", "Pinned", "x")
o.rebind("SUPER + M", "Music player", "cliamp")
''')

# ---- plugins ---------------------------------------------------------------------
sec = p.check_plugins(OLD, NEW)
titles = [i["title"] for i in sec["items"]]
detail = " ".join(i["detail"] for i in sec["items"])
check("plugin using a removed Ui type is flagged as breaking",
      any(t == "Fancy Bar will stop working" for t in titles), titles)
tech = " ".join(i.get("tech", "") for i in sec["items"])
check("the breaking item says what to do and gives the command",
      any(i.get("action") and i.get("command") == "omarchy plugin update someone.bar" for i in sec["items"]), sec["items"])
check("the removed type is named in the technical details", "ScreenMoveRemap" in tech, tech)
check("the plain explanation has no jargon", "ScreenMoveRemap" not in detail and "qs.Ui" not in detail, detail)
check("a plugin using only surviving types is listed as fine", "Should keep working: Fine" in titles, titles)
check("section severity is high", sec["severity"] == "high", sec["severity"])
check("removed API list is exposed", "qs.Ui.ScreenMoveRemap" in sec["removedApi"], sec["removedApi"])

# Preflight itself broken by a release: its own finding, saying what that means for its after-update check.
me = os.path.join(PLUGINS, p.PLUGIN_ID)
write(os.path.join(me, "manifest.json"), json.dumps({"id": p.PLUGIN_ID, "name": "Update Preflight"}))
write(os.path.join(me, "Panel.qml"), "import QtQuick\nimport qs.Ui\nItem { ScreenMoveRemap {} }\n")
sec = p.check_plugins(OLD, NEW)
mine = next((i for i in sec["items"] if i["title"] == "Preflight itself needs an update first"), None)
check("when a release breaks Preflight itself, it says so first", mine is not None and mine["severity"] == "high",
      [i["title"] for i in sec["items"]])
check("and explains you'd lose its after-update check", mine is not None and "after-update check" in mine["detail"])
check("and that the update itself doesn't depend on it", mine is not None and "doesn't depend on Preflight" in mine["action"])
check("with the command to update it", mine is not None and mine["command"] == f"omarchy plugin update {p.PLUGIN_ID}")
shutil.rmtree(me)

# ---- swap labels ----------------------------------------------------------------
def roles(desc):
    return [(w["to"], w["role"]) for w in p.change_visual(desc)["swaps"]]
check("a swap Omarchy names a role for keeps it", roles("Replace Nautilus with Files as the file manager") == [("Files", "file manager")])
check("a swap without one gets it from the app", roles("Replace imv and mpv with Omaview") == [("Omaview", "photos, videos and music")])
check("each swap in a pair gets its own, unless the name already says it",
      roles("Replace Plymouth with the Omarchy boot splash, and SDDM with greetd's login screen")
      == [("Omarchy boot splash", "boot screen"), ("greetd's login screen", "")])
check("an unknown app gets no made-up label", roles("Replace foo with bar") == [("bar", "")])

# ---- clone drift -----------------------------------------------------------------
p.user_plugins_orig = p.user_plugins
p.user_plugins = lambda: [dict(x, clonedFrom="omarchy.bar") if x["id"] == "someone.bar" else x for x in p.user_plugins_orig()]
sec = p.check_plugins(OLD, NEW)
check("a clone of a changed built-in is reported", any("customized omarchy.bar" in i["title"] for i in sec["items"]),
      [i["title"] for i in sec["items"]])
p.user_plugins = p.user_plugins_orig

# ---- keybindings -----------------------------------------------------------------
sec = p.check_bindings(OLD, NEW)
by_title = {i["title"]: i for i in sec["items"]}
check("new default on a key you bound is a conflict", "Super + K will do two things at once" in by_title, list(by_title))
check("conflict tells you how to fix it", "o.rebind" in by_title.get("Super + K will do two things at once", {}).get("action", ""))
check("rebinding a default that disappears is flagged", "Your shortcut Super + P may stop working" in by_title, list(by_title))
check("keys read the way Omarchy writes them", all("SUPER" not in t for t in by_title), list(by_title))
check("a keycode spelling of the same key is not a removal", not any("GRAVE" in t for t in by_title), list(by_title))
check("keyboard.key() bindings are read", not any("SLASH" in t for t in by_title), list(by_title))
check("a default you rebound is not reported as changing", not any(t.startswith("SUPER + M changes") for t in by_title), list(by_title))
check("commented-out bindings are ignored", not any("SUPER + Q" in t for t in by_title), list(by_title))

# ---- migrations ------------------------------------------------------------------
profile = {"dmi": "LENOVO ThinkPad X1 Carbon 7th", "gpus": ["intel"], "cpu": "Intel i7", "arch": "x86_64",
           "words": "lenovo 20qd thinkpad x1 carbon 7th intel x86_64", "memGiB": 16}
sec = p.check_migrations(NEW, profile)
titles = [i["title"] for i in sec["items"]]
check("migrations already run are skipped", sec["counts"]["pending"] == 3, sec["counts"])
check("other hardware is skipped", sec["counts"]["other"] == 1, sec["counts"])
check("replacing an app is said plainly", "Omaview replaces imv and mpv" in titles, titles)
check("removed packages you have are listed", any(t.startswith("Removes 1 program you have: imv") for t in titles), titles)
check("the reinstall command is offered", any(i.get("command") == "omarchy pkg add imv" for i in sec["items"]), sec["items"])
check("quiet changes are grouped, not listed one by one", any(t.startswith("Developer tools") for t in titles), titles)
check("the plugin calling a removed program is named",
      any("Fancy Bar" in i["detail"] for i in sec["items"] if i["title"].startswith("Removes")), sec["items"][:2])

cases = [
    ("Show the disk unlock prompt on the Lenovo IdeaPad Slim 5x", "other"),
    ("Give the ThinkPad X1 Carbon its fan curve", "yours"),
    ("Give the ASUS Zenbook A16 working speakers", "other"),
    ("Let Intel GPUs map all of RAM but 8 GiB, not half", "yours"),
    ("Switch NVIDIA machines on linux-omarchy from DKMS to prebuilt", "other"),
    ("Install and enable intel-lpmd on Arrow Lake-U laptops", "maybe"),
    ("Tune zram and reclaim for 8 GiB machines", "other"),
    ("Install CMake for building Omarchy-style apps", "yours"),
    ("Install the FaceTime HD camera driver on Intel Macs that have one", "other"),
]
for desc, want in cases:
    got = p.migration_scope(desc, profile)
    check(f"scope {want}: {desc[:50]}", got == want, got)

# ---- package removals, in every shape the 4.6 migrations use -----------------------------
nautilus_like = """echo "Replace Nautilus with Files as the file manager"
# Nautilus goes, with its extensions
nautilus_packages=()
for package_name in nautilus nautilus-python sushi; do
  installed=$(pacman -Qq "$package_name" 2>/dev/null) && nautilus_packages+=("$installed")
done
removing=()
if (( ${#nautilus_packages[@]} )); then
  removal=$(pacman -Rc --print --print-format %n "${nautilus_packages[@]}")
  mapfile -t removing <<<"$removal"
fi
if [[ -z $needed_by ]]; then
  sudo pacman -Rn --noconfirm "${removing[@]}"
fi
"""
_, r, c = p.package_changes(nautilus_like)
check("a list built in a loop and removed with pacman -R is found", r == {"nautilus", "nautilus-python", "sushi"}, r)
check("pacman -Rc marks it as taking dependents too", c is True)
kvantum_like = """targets=()
for pkg in kvantum-qt5 kvantum; do
  pacman -Q "$pkg" &>/dev/null && targets+=("$pkg")
done
if pacman -Rs --print "${targets[@]}" >/dev/null 2>&1; then
  sudo pacman -Rns --noconfirm "${targets[@]}" ||
    echo "Could not remove Kvantum" >&2
fi
"""
check("a list of loop variables resolves to the names", p.package_changes(kvantum_like)[1] == {"kvantum", "kvantum-qt5"})
check("a dry run (--print) alone is not a removal", p.package_changes('pacman -Rs --print cups-browsed >/dev/null\n')[1] == set())
check("plain sudo pacman -Rn is a removal", p.package_changes("  sudo pacman -Rn --noconfirm yaru-icon-theme\n")[1] == {"yaru-icon-theme"})
check("a command quoted in an echo message is not a removal",
      p.package_changes('echo "remove it then with: omarchy-pkg-drop linux-n1x linux-n1x-headers"\n')[1] == set())
check("a commented-out removal is not a removal", p.package_changes("# omarchy-pkg-drop evince\n")[1] == set())
check("omarchy-pkg-drop with an array literal is found",
      p.package_changes("to_drop=()\nto_drop+=(dell-xps13-sidecar-amps)\nomarchy-pkg-drop \"${to_drop[@]}\"\n")[1] == {"dell-xps13-sidecar-amps"})
check("omarchy-pkg-drop with names still works", p.package_changes("omarchy-pkg-drop imv mpv-mpris\n")[1] == {"imv", "mpv-mpris"})
check("additions are still found", p.package_changes("omarchy-pkg-add papers xdg-user-dirs\n")[0] == {"papers", "xdg-user-dirs"})
check("a script that removes nothing reports nothing", p.package_changes("echo hi\nhyprctl reload\n") == (set(), set(), False))

# ---- versions --------------------------------------------------------------------
check("upstream version strips epoch and pkgrel", p.upstream_version("1:7.3.6-11") == "7.3.6")
check("rc versions get a dash", p.upstream_version("4.6.0rc3-1") == "4.6.0-rc3", p.upstream_version("4.6.0rc3-1"))
check("minor bump is a feature release", p.version_jump("0.56.2-4", "0.57.2-12") == "feature")
check("patch bump is a fix", p.version_jump("6.12.0-3", "6.12.1-1") == "fix")
check("pkgrel-only is a rebuild", p.version_jump("0.3.2.r7.g2b-1", "0.3.2.r7.g2b-15") == "rebuild")
check("two-part version patch is a fix", p.version_jump("262.1-1", "262.2-1") == "fix")
check("date versions are feature drops", p.version_jump("20260916-1", "20261124-1") == "feature")

# ---- core grouping ---------------------------------------------------------------
sec = p.check_core([("qt6-base", "6.12.0-3", "6.12.1-1"), ("qt6-declarative", "6.12.0-1", "6.12.1-1"),
                    ("hyprland", "0.56.2-4", "0.57.2-12"), ("bat", "0.26-1", "0.27-1")])
titles = [i["title"] for i in sec["items"]]
check("a kernel or Hyprland update says to restart", titles[0] == "Restart after updating", titles)
core_line = next(i for i in sec["items"] if "core part" in i["title"])
core_rows = core_line["visual"]["rows"]
check("core parts are a table, each with what it does",
      {"name": "Hyprland", "note": "draws and arranges your windows", "tag": "bigger update"} in core_rows, core_rows)
check("Qt's three packages count once", [r["name"] for r in core_rows].count("Qt 6") == 1, core_rows)
check("versions live in the technical details", "0.56.2 → 0.57.2" in core_line.get("tech", "") and "0.56" not in core_line["detail"], core_line)

# ---- post-update: shell log scan --------------------------------------------------
runtime = os.path.join(TMP, "run")
write(os.path.join(runtime, "quickshell", "by-pid", str(os.getpid()), "log.log"),
      "2026-12-06 INFO qml: started\n"
      f"2026-12-06 WARN file://{PLUGINS}/someone.bar/Bar.qml:5:3: ScreenMoveRemap is not a type\n"
      f"2026-12-06 DEBUG qml: Local plugin changed, reloading: someone.fine\n")
os.environ["XDG_RUNTIME_DIR"] = runtime
errs = p.shell_log_errors(["someone.bar", "someone.fine"])
check("a QML error in a plugin is found in the shell log", "someone.bar" in errs, errs)
check("ordinary log lines are not errors", "someone.fine" not in errs, errs)

# ---- notifications -----------------------------------------------------------------
report = {"target": "4.6.0-1", "risk": "high", "warnings": 3, "sections": [
    {"id": "plugins", "items": [{"severity": "high"}, {"severity": "high"}]},
    {"id": "patches", "items": [{"severity": "high"}]}]}
head, body = p.risk_message(report)
check("headline names the release", head == "Omarchy 4.6 is ready to install", head)
check("body says how many things to do first", body.startswith("Do 3 things first"), body)
check("body fits a notification (about two lines)", len(body) <= 90, len(body))
head, body = p.risk_message({"target": "4.6.1-1", "risk": "low", "sections": []})
check("a safe release says so", body.startswith("Safe to update") and head == "Omarchy 4.6.1 is ready to install", (head, body))

# ---- before/after snapshot -----------------------------------------------------------
os.makedirs(p.CACHE_DIR, exist_ok=True)
edited = os.path.join(TMP, "edited.sh")
write(edited, "mine\n")
p.installed_version = lambda pkg: {"omarchy": "4.6.0-1"}.get(pkg, "")
p.shell_plugin_list = lambda: [{"id": "someone.fine", "enabled": True}]
p.write_json(p.PRE_UPDATE_PATH, {"at": 1, "version": "4.5.0-3", "plugins": [{"id": "someone.fine", "enabled": True},
                                                                              {"id": "someone.gone", "enabled": True}],
                                 "edits": {edited: p.file_digest(edited)}})
p.backup_edit(edited)
write(edited, "omarchy's copy\n")
p.edited_files = lambda: {}
p.refresh_baseline()
check("the before snapshot survives until the update is checked",
      p.read_json(p.PRE_UPDATE_PATH)["version"] == "4.5.0-3")
v = p.verify_after_update(force=True)
titles = [i["title"] for i in v["items"]]
check("a plugin missing after the update is flagged", "someone.gone is missing" in titles, titles)
check("a replaced edit is flagged", any("was undone" in t for t in titles), titles)
check("the saved copy can be compared", any(i.get("command", "").startswith("diff ") for i in v["items"]), v["items"])
check("plugins that survived are named", "Still working: someone.fine" in titles, titles)
check("a forced check is final", v["final"] is True)
p.refresh_baseline()
check("after the final check the snapshot moves to the new version",
      p.read_json(p.PRE_UPDATE_PATH)["version"] == "4.6.0-1")
sent = []
p.run = (lambda real: (lambda argv, *a, **k: (sent.append(argv), (0, "", ""))[1] if argv[0] == "omarchy-notification-send" else real(argv, *a, **k)))(p.run)
check("simulations against a test cache never notify the real desktop", p.send_notification("low", "h", "b", "{}") == (0, "") and not sent)
saved = (p.verify_after_update, p.cmd_status, p.wait_for_shell)
p.verify_after_update = lambda force=False: v
p.cmd_status = lambda fresh=False: {}
p.wait_for_shell = lambda t: False
os.environ["PREFLIGHT_CACHE_DIR"] = ""
p.cmd_post_update()
os.environ["PREFLIGHT_CACHE_DIR"] = p.CACHE_DIR
p.verify_after_update, p.cmd_status, p.wait_for_shell = saved
check("the after-update notification names the problem, not just 'something'",
      bool(sent) and "someone.gone is missing" in sent[-1][7] and "something" not in sent[-1][7], sent[-1:])
check("the after-update notification says what to do", bool(sent) and "Reinstall" in sent[-1][8], sent[-1:])
check("the after-update notification goes out once, whoever sends it", p.notify_after(p.read_json(p.VERIFY_PATH)) is False)
check("a dismissed check stays hidden", (p.cmd_dismiss_verify() and p.verify_after_update()) is None)

# ---- without a hook: the service checks once the update has finished -------------------
os.remove(p.VERIFY_PATH)
p.write_json(p.PRE_UPDATE_PATH, {"at": 1, "version": "4.5.0-3", "plugins": [{"id": "someone.fine", "enabled": True},
                                                                              {"id": "someone.gone", "enabled": True}], "edits": {}})
real_running = p.update_running
p.update_running = lambda: True
check("while the update is still running, nothing is checked yet", p.verify_after_update() is None and not os.path.exists(p.VERIFY_PATH))
p.update_running = lambda: False
v2 = p.verify_after_update()
check("once it has finished, the check runs and is final", v2 is not None and v2["final"] is True and v2["notified"] is False)
sent.clear()
os.environ["PREFLIGHT_CACHE_DIR"] = ""
r = p.cmd_notify()
os.environ["PREFLIGHT_CACHE_DIR"] = p.CACHE_DIR
check("the service sends the after-update notification", r.get("after") is True and any("After updating" in a[7] for a in sent), sent)
check("and only once", p.cmd_notify().get("after") is False)
p.update_running = real_running

# ---- Preflight writes only inside its own folders ----------------------------------------
check("the welcome notification goes out once", p.cmd_welcome()["sent"] is True and p.cmd_welcome()["sent"] is False)
check("the how-to-open card shows until Got it", p.intro_state()["seen"] is False and p.cmd_intro_seen()["ok"] and p.intro_state()["seen"] is True)
check("the card offers lines to paste, not edits", "SUPER + ALT + U" in p.intro_state()["keybinding"] and '"update.preflight"' in p.intro_state()["menuLine"])
try:
    p.write_json(os.path.join(TMP, "config", "omarchy", "anything.json"), {})
    refused = False
except PermissionError:
    refused = True
check("writing anywhere outside its own folders is refused", refused and not os.path.exists(os.path.join(TMP, "config", "omarchy", "anything.json")))
for cmd in ("install", "uninstall", "setup-skip"):
    check(f"the removed '{cmd}' command does nothing", p.main(["preflight.py", cmd]) == 2)
write(p.CONFIG_PATH, '{"checkHours": 3, "showTechnical": true}')
before_cfg = open(p.CONFIG_PATH).read()
check("your config file is read", p.load_config()["checkHours"] == 3 and p.load_config()["showTechnical"] is True)
p.cmd_set("showTechnical", "false")
check("the panel's switches are saved in Preflight's own folder, never your config file",
      open(p.CONFIG_PATH).read() == before_cfg and p.load_config()["showTechnical"] is False
      and p.read_json(p.SETTINGS_PATH)["showTechnical"] is False)
os.remove(p.CONFIG_PATH)

# ---- GitHub issue search: hardware only when opted in -----------------------------------
sent_q = []
def fake_get(path, params=None):
    sent_q.append(params["q"]); return {"items": []}
real_get, real_terms = p.github_get, p.hardware_terms
p.github_get = fake_get
p.hardware_terms = lambda profile: [("Your computer's model family", "ThinkPad X1 Carbon 7th"), ("Your graphics card maker", "NVIDIA")]
prof = {"gpus": ["nvidia"], "arch": "x86_64", "dmi": "ThinkPad"}
sec = p.check_known_issues("4.6.0-1", prof)
check("by default only the generic regression search is sent", len(sent_q) == 1 and "regression" in sent_q[0]
      and "ThinkPad" not in " ".join(sent_q) and "NVIDIA" not in " ".join(sent_q), sent_q)
offer = next((i for i in sec["items"] if "computers like yours" in i["title"]), None)
check("the opt-in lists exactly what it would send, always visible",
      offer is not None and [r["name"] for r in offer["visual"]["rows"]] == ["ThinkPad X1 Carbon 7th", "NVIDIA"], offer)
check("the default title doesn't claim to know your computer", sec["title"].startswith("Known problems in Omarchy"), sec["title"])
sent_q.clear()
sec = p.check_known_issues("4.6.0-1", prof, hardware=True)
check("opting in adds the hardware searches", any("ThinkPad X1 Carbon 7th" in q for q in sent_q) and any("NVIDIA" in q for q in sent_q), sent_q)
check("opting in can be undone from the same place", any("hardwareLookups false" in i.get("command", "") for i in sec["items"]))
p.github_get, p.hardware_terms = real_get, real_terms
check("hardware lookups are off unless set", p.load_config()["hardwareLookups"] is False)
check("the setting can be turned on", p.cmd_set("hardwareLookups", "true")["ok"] and p.load_config()["hardwareLookups"] is True)
p.cmd_set("hardwareLookups", "false")
# The menu line the README and card offer, pasted into a menu file, for Omarchy's own parser (tests/run.sh).
menu_check = os.path.join(TMP, "menu-check.jsonc")
write(menu_check, '{\n  "personal": {"label":"Personal"},\n  // a comment\n  ' + p.MENU_LINE.replace('"update.preflight"', '"update.preflight"') + '\n}\n')
print("MENU_FILE_FOR_NODE " + menu_check)

readme = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "README.md"), encoding="utf-8").read()
check("the README's shortcut line is exactly the one the card offers", p.KEYBINDING in readme)
check("the README's menu line is exactly the tested one", p.MENU_LINE in readme)

# ---- the real program, in a throwaway home: only its own folders change --------------------
import subprocess, tempfile as _tf
home = _tf.mkdtemp(prefix="preflight-home-")
decoys = {
    ".config/omarchy/extensions/omarchy-menu.jsonc": '{\n  "personal": {"label":"Personal"}\n}\n',
    ".config/omarchy/hooks/post-update.d/preflight": "#!/bin/bash\necho someone else's hook\n",
    ".config/omarchy/preflight.json": '{"checkHours": 6}\n',
    ".config/hypr/bindings.lua": "-- mine\n",
}
for rel, text in decoys.items():
    write(os.path.join(home, rel), text)
def tree(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            full = os.path.join(d, f)
            st = os.lstat(full)
            out[os.path.relpath(full, root)] = (st.st_mtime_ns, st.st_size, p.file_digest(full) if os.path.isfile(full) else "")
    return out
before = tree(home)
env = {k: v for k, v in os.environ.items() if not k.startswith(("PREFLIGHT_", "XDG_CONFIG", "XDG_CACHE", "XDG_STATE"))}
env.update({"HOME": home, "PREFLIGHT_NO_GITHUB": "1", "PREFLIGHT_NO_NOTIFY": "1"})
backend = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "preflight.py")
for args in (["status"], ["notify"], ["welcome"], ["intro-seen"], ["set", "showTechnical", "true"],
             ["set", "hardwareLookups", "true"], ["begin-update"], ["dismiss-verify"], ["report"],
             ["install"], ["uninstall"], ["setup-skip"]):
    subprocess.run(["python3", backend] + args, env=env, capture_output=True, timeout=300)
after = tree(home)
changed = sorted(k for k in after if before.get(k) != after[k])
allowed = (".cache/omarchy-preflight/", ".local/state/omarchy-preflight/")
check("every command leaves your menu, hooks, config and bindings byte-for-byte alone",
      all(before[k] == after.get(k) for k in decoys), [k for k in decoys if before[k] != after.get(k)])
check("everything it wrote is inside its own two folders", changed and all(k.startswith(allowed) for k in changed),
      [k for k in changed if not k.startswith(allowed)])
check("and it really did save its switches there", os.path.exists(os.path.join(home, ".local/state/omarchy-preflight/settings.json")))
shutil.rmtree(home, ignore_errors=True)

# ---- "don't make users guess": every finding says what to do -----------------------
p.installed_version = lambda pkg: {"evince": "48-1", "imv": "5-1"}.get(pkg, "")
all_sections = [p.check_plugins(OLD, NEW), p.check_bindings(OLD, NEW), p.check_migrations(NEW, profile),
                p.check_core([("hyprland", "0.56.2-4", "0.57.2-12")]), p.check_rollback()]
for sec in all_sections:
    check(f"section '{sec['title']}' explains what it checks", len(sec.get("explain", "")) > 20, sec.get("explain"))
    for it in sec["items"]:
        if it["severity"] in ("high", "warn", "ok") and not it["title"].startswith("…"):
            check(f"'{it['title'][:50]}' says what to do", bool(it.get("action")), it)
        check(f"'{it['title'][:50]}' keeps paths and raw names out of the title",
              not re.search(r"\$OMARCHY_PATH|/usr/share|qs\.\w+|SUPER \+", it["title"]), it["title"])

# ---- output hygiene --------------------------------------------------------------
long = p.clip("x" * 1000)
check("long text is clipped", len(long) <= p.MAX_TEXT, len(long))
check("control characters are collapsed", "\n" not in p.clip("a\nb\tc"))

print()
print("all passed" if fails == 0 else f"{fails} failed")
sys.exit(1 if fails else 0)
