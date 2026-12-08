#!/usr/bin/env python3
"""Backend tests on synthetic Omarchy trees: python3 tests/backend_test.py

Builds an "installed" and a "next release" tree plus a fake ~/.config, then checks that each
analysis finds what it should. Needs no network, root, or real update.
"""
import json
import os
import re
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
check("the hook's check is final", v["final"] is True)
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
check("a dismissed check stays hidden", (p.cmd_dismiss_verify() and p.verify_after_update()) is None)

# ---- hook and menu entry -------------------------------------------------------------
p.HOOKS_DIR = os.path.join(TMP, "hooks")
p.MENU_PATH = os.path.join(TMP, "menu.jsonc")
original = '{\n  "personal": {"label":"Personal"}\n  // a comment\n}\n'
write(p.MENU_PATH, original)
check("nothing is set up until asked", p.setup_state() == dict(p.setup_state(), hook=False, menu=False, asked=False))
check("the welcome notification goes out once", p.cmd_welcome()["sent"] is True and p.cmd_welcome()["sent"] is False)
check("the setup card is still waiting after the welcome", p.setup_state()["asked"] is False)
check("not now is remembered and writes nothing", p.cmd_setup_skip()["ok"] and p.setup_state()["asked"] is True
      and not os.path.exists(p.MENU_PATH.replace("menu.jsonc", "none")) and p.read_text(p.MENU_PATH) == original)
os.remove(p.SETUP_PATH)
check("install adds both", p.cmd_install() == {"ok": True, "hook": "added", "menu": "added"})
check("adding both counts as an answer", p.setup_state()["asked"] and p.setup_state()["hook"] and p.setup_state()["menu"])
check("install is idempotent", p.cmd_install() == {"ok": True, "hook": "present", "menu": "present"})
menu = open(p.MENU_PATH).read()
check("no comment follows a value on the same line (Omarchy's reader only strips whole-line comments)",
      not any("//" in l and not l.strip().startswith("//") and "://" not in l for l in menu.splitlines()), menu)
check("the hook exits quietly once the plugin is gone", "|| exit 0" in open(os.path.join(p.HOOKS_DIR, "post-update.d", "preflight")).read())
p.cmd_uninstall()
check("uninstall restores the menu file exactly", open(p.MENU_PATH).read() == original)
check("uninstall removes the hook", not os.path.exists(os.path.join(p.HOOKS_DIR, "post-update.d", "preflight")))

# ---- hooks Preflight didn't write are never touched -------------------------------------
hp = p.hook_path()
os.makedirs(os.path.dirname(hp), exist_ok=True)
write(hp, "#!/bin/bash\necho my own post-update hook\n")
check("someone else's hook at our path is refused, not overwritten",
      p.install_hook() == "conflict" and "my own" in p.read_text(hp))
check("setup reports the conflict", p.setup_state()["hookConflict"] is True and p.setup_state()["hook"] is False)
check("uninstall keeps a hook it didn't write", p.uninstall_hook() == "kept" and os.path.exists(hp))
os.remove(hp)
target = os.path.join(TMP, "elsewhere.sh"); write(target, "#!/bin/bash\n")
os.symlink(target, hp)
check("a symlink at our path is refused", p.install_hook() == "conflict" and os.path.islink(hp) and p.read_text(target) == "#!/bin/bash\n")
check("uninstall never removes a symlink", p.uninstall_hook() == "kept" and os.path.islink(hp))
os.remove(hp)
check("a fresh install writes the hook", p.install_hook() == "added" and p.owns_hook(hp))
old_body = p.HOOK_BODY
write(hp, old_body + "echo I changed this\n")
check("an edited Preflight hook is no longer treated as ours", p.install_hook() == "conflict" and p.uninstall_hook() == "kept")
os.remove(hp)
p.install_hook()
p.HOOK_BODY = old_body + "# a newer Preflight\n"
check("an unchanged older Preflight hook is upgraded in place", p.install_hook() == "updated" and p.read_text(hp) == p.HOOK_BODY)
check("and the unchanged hook it installed is removed", p.uninstall_hook() == "removed" and not os.path.exists(hp))
p.HOOK_BODY = old_body

# ---- a save that lands while Preflight works is never overwritten or deleted --------------
def save_during_check(after_path, text):
    """Wrap owns_hook so that, when it is asked about a moved-aside file, someone saves at after_path first."""
    real = p.owns_hook
    def wrapped(f):
        if ".preflight-check-" in f and not os.path.lexists(after_path):
            write(after_path, text)
        return real(f)
    return real, wrapped

hp = p.hook_path()
for f in os.listdir(os.path.dirname(hp)):
    os.remove(os.path.join(os.path.dirname(hp), f))
p.install_hook()
real, p.owns_hook = save_during_check(hp, "#!/bin/bash\necho saved mid-uninstall\n")
check("uninstall can't delete a hook saved while it worked",
      p.uninstall_hook() == "removed" and "saved mid-uninstall" in p.read_text(hp))
p.owns_hook = real
os.remove(hp)
p.install_hook()
old_body = p.HOOK_BODY
p.HOOK_BODY = old_body + "# a newer Preflight\n"
real, p.owns_hook = save_during_check(hp, "#!/bin/bash\necho saved mid-upgrade\n")
check("an upgrade can't overwrite a hook saved while it worked",
      p.install_hook() == "conflict" and "saved mid-upgrade" in p.read_text(hp))
p.owns_hook = real
p.HOOK_BODY = old_body
left = [f for f in os.listdir(os.path.dirname(hp)) if f != os.path.basename(hp)]
check("anything left aside is hidden, so omarchy-hook never runs it", all(f.startswith(".") for f in left), left)
for f in os.listdir(os.path.dirname(hp)):
    os.remove(os.path.join(os.path.dirname(hp), f))

theirs = os.path.join(TMP, "theirs.txt")
write(theirs, "mine v1\n")
def keep_but_save(f):
    write(theirs, "mine v2\n")
    return "keep", None, "kept"
label, note = p.swap_file(theirs, keep_but_save)
check("a file put back never replaces a newer save", p.read_text(theirs) == "mine v2\n" and label == "kept" and ".preflight-check-" in note, note)
check("and the older copy is still there, hidden", any(".theirs.txt.preflight-check-" in f for f in os.listdir(TMP)))

write(p.MENU_PATH, original)
real_read = p.read_text
def read_then_save(path, *a, **k):
    out = real_read(path, *a, **k)
    if ".preflight-check-" in path and not os.path.lexists(p.MENU_PATH):
        with open(p.MENU_PATH, "w") as f:
            f.write('{\n  "saved": {"label":"Saved mid-install"}\n}\n')
    return out
p.read_text = read_then_save
check("adding the menu entry can't overwrite a menu saved while it worked",
      p.install_menu() == "conflict" and "Saved mid-install" in real_read(p.MENU_PATH))
p.read_text = real_read

real_menu = os.path.join(TMP, "dotfiles", "omarchy-menu.jsonc")
write(real_menu, original)
os.remove(p.MENU_PATH)
os.symlink(real_menu, p.MENU_PATH)
check("a symlinked menu is edited where it points, and stays a symlink",
      p.install_menu() == "added" and os.path.islink(p.MENU_PATH) and '"update.preflight"' in p.read_text(real_menu))
check("and the entry comes out the same way", p.uninstall_menu() == "removed" and os.path.islink(p.MENU_PATH) and p.read_text(real_menu) == original)
os.remove(p.MENU_PATH)
write(p.MENU_PATH, original)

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
write(os.path.join(TMP, "menu-out.jsonc"), "")
p.MENU_PATH = os.path.join(TMP, "menu-check.jsonc")
write(p.MENU_PATH, original)
p.cmd_install()
print("MENU_FILE_FOR_NODE " + p.MENU_PATH)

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
