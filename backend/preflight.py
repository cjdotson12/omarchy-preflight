#!/usr/bin/env python3
"""Preflight: see what an Omarchy update will change on *this* machine before you run it.

Commands (all print one JSON object on stdout):
  status            Pending updates, installed/target Omarchy version, cached report summary,
                    and the post-update check once an update has landed.
  analyze           Fetch the pending omarchy packages from your own pacman repo, compare them
                    with what is installed, and write the full report.
  report            Print the cached report (no work).
  begin-update      Record the pre-update state now (status also keeps it current).
  dismiss-verify    Hide the post-update result.
  notify            Send a desktop notification if the risk for the pending release changed.
  post-update       Check plugins and edits survived the update, notify once, print a summary. The service
                    does this on its own; this command is for a post-update hook you add yourself.
  welcome           The one-time "Preflight is on" notification.
  intro-seen        Hide the panel's "how to open Preflight" card.

Preflight writes only inside its own two folders: ~/.cache/omarchy-preflight (downloads, reports, copies of
edited Omarchy files) and ~/.local/state/omarchy-preflight (the panel's switches). write_json refuses any other
path. It never edits your menu, hooks or settings files; ~/.config/omarchy/preflight.json is read, never written.

Nothing here runs anything from the downloaded packages: they are unpacked into the cache and
read as text. The only network access is your configured pacman mirror (for the omarchy
packages) and, unless disabled, the public GitHub API for release notes and open issues.
"""

import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = 1
GITHUB_REPO = "omacom/omarchy"
OMARCHY_PACKAGES = ("omarchy", "omarchy-settings")
MAX_PKG_BYTES = 300 * 1024 * 1024
MAX_API_BYTES = 2 * 1024 * 1024
HTTP_TIMEOUT = 20
MAX_ITEMS = 60
MAX_TEXT = 400

HOME = os.path.expanduser("~")
XDG_CONFIG = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
XDG_CACHE = os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache")
XDG_STATE = os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state")

# Overridable for tests.
OMARCHY_PATH = os.environ.get("PREFLIGHT_OMARCHY_PATH") or os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy"
CACHE_DIR = os.environ.get("PREFLIGHT_CACHE_DIR") or os.path.join(XDG_CACHE, "omarchy-preflight")
PLUGINS_DIR = os.environ.get("PREFLIGHT_PLUGINS_DIR") or os.path.join(XDG_CONFIG, "omarchy", "plugins")
HYPR_DIR = os.environ.get("PREFLIGHT_HYPR_DIR") or os.path.join(XDG_CONFIG, "hypr")
MIGRATION_STATE = os.environ.get("PREFLIGHT_MIGRATION_STATE") or os.path.join(XDG_STATE, "omarchy", "migrations")
STATE_DIR = os.environ.get("PREFLIGHT_STATE_DIR") or os.path.join(XDG_STATE, "omarchy-preflight")
# Yours, optional, read only: Preflight never writes it.
CONFIG_PATH = os.environ.get("PREFLIGHT_CONFIG") or os.path.join(XDG_CONFIG, "omarchy", "preflight.json")
# The panel's switches (technical details, hardware searches), saved in Preflight's own folder.
SETTINGS_PATH = os.path.join(STATE_DIR, "settings.json")
INTRO_PATH = os.path.join(STATE_DIR, "intro.json")


def load_config():
    """Optional ~/.config/omarchy/preflight.json:
    {"checkHours": 6, "autoAnalyze": true, "githubLookups": true, "hardwareLookups": false, "showTechnical": false}.
    hardwareLookups is off until you turn it on: only then does the GitHub issue search include your model family,
    GPU vendor or CPU architecture."""
    cfg = {"checkHours": 6, "autoAnalyze": True, "githubLookups": True, "hardwareLookups": False, "showTechnical": False}
    for path in (CONFIG_PATH, SETTINGS_PATH):  # the panel's saved switches win over the optional config file
        try:
            with open(path, "r", encoding="utf-8") as f:
                user = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(user, dict):
            continue
        if isinstance(user.get("checkHours"), int) and 1 <= user["checkHours"] <= 48:
            cfg["checkHours"] = user["checkHours"]
        for k in ("autoAnalyze", "githubLookups", "hardwareLookups", "showTechnical"):
            if isinstance(user.get(k), bool):
                cfg[k] = user[k]
    return cfg


CONFIG = load_config()
NO_NETWORK = os.environ.get("PREFLIGHT_NO_GITHUB") == "1" or not CONFIG["githubLookups"]

REPORT_PATH = os.path.join(CACHE_DIR, "report.json")
STATUS_PATH = os.path.join(CACHE_DIR, "status.json")
PRE_UPDATE_PATH = os.path.join(CACHE_DIR, "pre-update.json")
VERIFY_PATH = os.path.join(CACHE_DIR, "verify.json")
NOTIFIED_PATH = os.path.join(CACHE_DIR, "notified.json")
EDITS_DIR = os.path.join(CACHE_DIR, "edits")
PLUGIN_ID = "io.github.cjdotson12.preflight"
SUMMON = ["omarchy-shell", "shell", "summon", PLUGIN_ID]

# Packages whose updates change how the desktop itself behaves.
CORE_PACKAGES = [
    ("linux", r"^linux(-omarchy|-zen|-lts|-hardened|-aurora)?$", "Kernel"),
    ("hyprland", r"^hyprland$", "Hyprland (window manager)"),
    ("aquamarine", r"^aquamarine$", "Aquamarine (Hyprland's display backend)"),
    ("quickshell", r"^quickshell$", "Quickshell (runs the Omarchy shell and every plugin)"),
    ("qt6", r"^qt6-(base|declarative|wayland)$", "Qt 6 (the toolkit plugins are written in)"),
    ("mesa", r"^mesa$", "Mesa graphics drivers"),
    ("nvidia", r"^nvidia(-open|-utils|-580xx.*)?(-dkms)?$", "NVIDIA driver"),
    ("firmware", r"^linux-firmware$", "Linux firmware"),
    ("systemd", r"^systemd$", "systemd"),
    ("pipewire", r"^pipewire$", "PipeWire audio"),
    ("glibc", r"^glibc$", "glibc"),
    ("titlebars", r"^omarchy-hyprland-titlebars$", "Omarchy titlebars (Hyprland plugin)"),
]

# Words in a migration's description that tie it to particular hardware. Model words decide on
# their own; a vendor word alone ("Lenovo") only matters when no model word is named.
MODEL_WORDS = [
    "zenbook", "vivobook", "proart", "rog ", "snapdragon", "qualcomm", "surface", "zbook", "omnibook",
    "xps", "alienware", "thinkpad", "yoga", "ideapad", "ideacentre", "legion", "aspire", "galaxy book",
    "razer", "macbook", "intel macs", "t2 mac", "apple silicon", "asahi", "gb10", "dgx", "n1x", "anduril",
    "bluechip", "flower", "framework", "raspberry", "beelink", "gpd", "aarch64", "arm ", "nvidia",
    "amd gpu", "intel gpu", "meteor lake", "arrow lake", "wildcat lake", "lunar lake", "lp-e core",
    "hp elitebook", "x1 carbon",
]
VENDOR_WORDS = ["asus", "hp ", "dell", "lenovo", "acer", "samsung", "microsoft", "apple", "msi"]
# Peripherals or parts this tool can't see; the migration itself checks before acting.
MAYBE_WORDS = ["mediatek", "xbox", "shure", "ipu7", "controller", "8 gib machines", "docked laptop",
               "dkms", "multi-kernel", "single-kernel"]


# ---------------------------------------------------------------------------- utilities

def clip(text, limit=MAX_TEXT):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run(argv, timeout=60, env=None):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def read_text(path, limit=4 * 1024 * 1024):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def own_path(path):
    """Preflight writes only inside its own cache and state folders. Anything else is a bug, so refuse it."""
    real = os.path.realpath(path)
    for root in (CACHE_DIR, STATE_DIR):
        r = os.path.realpath(root)
        if real == r or real.startswith(r + os.sep):
            return real
    raise PermissionError(f"Preflight only writes inside {CACHE_DIR} and {STATE_DIR}, not {path}")


def write_json(path, obj):
    """Write one of Preflight's own files in full, then swap it in, so a reader sees the old file or the new one,
    never part of one. The temp file is unique and in the same folder."""
    path = own_path(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def file_digest(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def vercmp(a, b):
    code, stdout, _ = run(["vercmp", a, b], timeout=5)
    if code == 0 and stdout.strip().lstrip("-").isdigit():
        return int(stdout.strip())
    return (a > b) - (a < b)


def upstream_version(pkgver):
    """'1:4.6.0-1' -> '4.6.0'; '4.6.0rc3-1' -> '4.6.0-rc3'."""
    v = pkgver.split(":", 1)[-1].rsplit("-", 1)[0]
    return re.sub(r"(\d)(rc|beta|alpha)(\d*)$", r"\1-\2\3", v)


def item(severity, title, detail="", action="", command="", tech="", visual=None, meta=""):
    """One finding. Every field is written for a specific reader:
    title   what happens, in plain words (anyone)
    detail  what it means for you (anyone)
    action  what to do; "Nothing to do" is said explicitly when that's the answer (anyone)
    command a command to copy, when there is one (anyone who wants it)
    tech    paths, versions, raw script descriptions (the curious; hidden unless asked for)
    visual  structured form the panel draws instead of prose: {"kind": "swap", "swaps": [{from, to, role}]},
            {"kind": "chips", "items": [...]}, or {"kind": "rows", "rows": [{name|keys, note, tag}]} (see chips, table)
    meta    one short dim line next to the title ("8 comments · active Dec 5")
    """
    d = {"severity": severity, "title": clip(title, 160), "detail": clip(detail, 600)}
    if action:
        d["action"] = clip(action, 300)
    if command:
        d["command"] = clip(command, 300)
    if tech:
        d["tech"] = clip(tech, 900)
    if visual:
        d["visual"] = visual
    if meta:
        d["meta"] = clip(meta, 80)
    return d


def chips(names, limit=16):
    names = [clip(n, 40) for n in names]
    return {"kind": "chips", "items": names[:limit], "more": max(0, len(names) - limit)}


def table(entries, limit=12):
    out = []
    for e in entries[:limit]:
        out.append({k: clip(v, 120) for k, v in e.items() if v})
    return {"kind": "rows", "rows": out, "more": max(0, len(entries) - limit)}


def section(sid, title, items, headline_ok, headline=None, explain=""):
    order = {"high": 3, "warn": 2, "info": 1, "ok": 0}
    worst = max((order[i["severity"]] for i in items), default=0)
    severity = {3: "high", 2: "warn", 1: "info", 0: "ok"}[worst]
    if headline is None:
        n_high = sum(1 for i in items if i["severity"] == "high")
        n_warn = sum(1 for i in items if i["severity"] == "warn")
        headline = headline_ok if not any(i["severity"] in ("high", "warn") for i in items) else (
            plural(n_high, "thing to do first", "things to do first") if n_high else
            plural(n_warn, "change you'll notice", "changes you'll notice"))
    extra = max(0, len(items) - MAX_ITEMS)
    items = items[:MAX_ITEMS]
    if extra:
        items.append(item("info", f"…and {extra} more"))
    return {"id": sid, "title": title, "severity": severity, "headline": clip(headline, 120),
            "explain": clip(explain, 400), "items": items}


GLOSSARY = {
    "nautilus": "Nautilus is the file manager you have now.",
    "files": "Files is Omarchy's new file manager; it still opens with Super + Shift + F.",
    "folio": "Folio is Omarchy's new file manager.",
    "evince": "Evince is the PDF and document viewer you have now.",
    "papers": "Papers is the newer GNOME document viewer that takes its place.",
    "imv": "imv is the image viewer you have now.",
    "mpv": "mpv is the video player you have now.",
    "omaview": "Omaview is Omarchy's new viewer for photos, videos and music.",
    "plymouth": "Plymouth draws the screen you see while the computer boots.",
    "sddm": "SDDM is the login screen you have now.",
    "greetd": "greetd runs Omarchy's new login screen.",
    "limine": "Limine is the boot menu you see when the computer starts.",
    "yaru": "Yaru is an icon theme; app icons will look different.",
    "qtengine": "Some apps (those built with Qt) will pick up your theme differently.",
    "google chrome": "Google Chrome is Google's browser; Chromium is the open-source version you have now.",
    "zram": "zram is compressed memory the system uses before it falls back to the disk.",
    "mise": "mise installs developer tools; these now come from the normal package manager instead.",
    "dock": "The dock is the app bar Omarchy shows on floating workspaces.",
    "close button": "Those apps lose their own × button; close windows with Super + W as always.",
}


# What each app is for, in a few words: the grey label after a swap ("Files · file manager"). Omarchy's
# migration usually says it ("Replace Nautilus with Files as the file manager"); when it doesn't ("Replace imv and
# mpv with Omaview"), this fills it in from the new app or the ones it replaces.
ROLES = {
    "files": "file manager", "folio": "file manager", "nautilus": "file manager",
    "papers": "document viewer", "evince": "document viewer",
    "omaview": "photos, videos and music", "imv": "image viewer", "mpv": "video player",
    "plymouth": "boot screen", "omarchy boot splash": "boot screen",
    "sddm": "login screen", "greetd": "login screen",
    "google chrome": "browser", "chromium": "browser",
}


def role_for(new, olds):
    """The role label for a swap Omarchy didn't name one for, or "" when the new name already says it."""
    for name in [new] + list(olds):
        key = name.lower().strip()
        role = ROLES.get(key) or next((r for k, r in ROLES.items() if key.startswith(k + " ") or key.endswith(" " + k)), "")
        if role:
            return "" if role.split()[-1] in new.lower() else role
    return ""


COMPONENTS = [
    # (pattern, plain name, what it is)
    (r"^linux(-omarchy|-zen|-lts|-hardened|-aurora)?$", "Linux kernel", "the core of the system; it talks to your hardware"),
    (r"^hyprland$", "Hyprland", "draws and arranges your windows"),
    (r"^aquamarine$", "Aquamarine", "the part of Hyprland that talks to your screens"),
    (r"^quickshell$", "Quickshell", "runs Omarchy's bar, menus and every plugin"),
    (r"^qt6-(base|declarative|wayland)$", "Qt 6", "the toolkit the bar, menus and plugins are built with"),
    (r"^mesa$", "Mesa", "graphics drivers for Intel and AMD"),
    (r"^nvidia(-open|-utils|-580xx.*)?(-dkms)?$", "NVIDIA driver", "graphics driver for NVIDIA cards"),
    (r"^linux-firmware$", "Firmware", "small programs your Wi-Fi, Bluetooth and graphics chips load at startup"),
    (r"^systemd$", "systemd", "starts and supervises everything in the background"),
    (r"^pipewire$", "PipeWire", "handles all sound"),
    (r"^glibc$", "glibc", "the basic library nearly every program uses"),
    (r"^omarchy-hyprland-titlebars$", "Omarchy titlebars", "draws the title bar on floating windows"),
]


RESTART_PATTERNS = (r"^linux(-omarchy|-zen|-lts|-hardened|-aurora)?$", r"^linux-firmware$", r"^systemd$", r"^glibc$",
                    r"^mesa$", r"^nvidia", r"^hyprland$", r"^aquamarine$")


# Changes you'll see on day one, each listed on its own.
NOTICE_RE = re.compile(r"^(replace\b|offer to switch|switch the default|(?!keep|bring back|restore|leave|install |give |"
                       r"show |match |remove the .* launcher).*\b(dock|close button|login screen|screensaver)\b)", re.I)
# Visual touches, listed together.
LOOKS_RE = re.compile(r"\b(icons?|title ?bars?|launchers?|theme)\b", re.I)


TUNING_RE = re.compile(r"zram|swap|memory|huge pages|THP|OOM|slice|NMI|watchdog|cpuidle|noatime|compress|fstab|kernel|"
                       r"initramfs|EFI|Limine|boot|power|CPU|journal|udev|module|firmware|DSP|Wi-Fi|suspend|sleep|"
                       r"hibernat|compaction|scheduler|latency|APST|ntsync", re.I)


TOOLS_RE = re.compile(r"\bmise\b|instead of mise|coding agent|agents?\b|AGENTS|skills?\b|\bPi\b|herdr|\bgh\b|\bgit\b|CLI|"
                      r"CMake|local models?|harness|Antigravity|Grok|Cursor", re.I)


def plural(n, one, many):
    return f"{n} {one}" if n == 1 else f"{n} {many}"


def listing(names, limit=6):
    names = list(names)
    if len(names) <= limit:
        return ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1] if names else ""
    return ", ".join(names[:limit]) + f" and {len(names) - limit} more"


# Plain words for the names that show up in Omarchy's change notes. Used to add a "what is that?" line.


def glossary_for(text):
    t = " " + text.lower() + " "
    return " ".join(v for k, v in GLOSSARY.items() if re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", t))


def package_descriptions(names, sync_db=None):
    """{name: description} from pacman (installed packages), or from the pending sync db for new ones."""
    out = {}
    if not names:
        return out
    argv = ["pacman", "-Qi"] + list(names) if sync_db is None else ["pacman", "-Si", "--dbpath", sync_db] + list(names)
    _, stdout, _ = run(argv, timeout=30)
    name = None
    for line in stdout.splitlines():
        if line.startswith("Name"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Description") and name:
            out[name] = line.split(":", 1)[1].strip()
    return out


def pretty_keys(keys):
    """'ALT + CTRL + SUPER + COMMA' -> 'Super + Ctrl + Alt + ,' in Omarchy's own order."""
    names = {"SUPER": "Super", "CTRL": "Ctrl", "SHIFT": "Shift", "ALT": "Alt", "COMMA": ",", "PERIOD": ".",
             "SLASH": "/", "GRAVE": "`", "RETURN": "Enter", "SPACE": "Space", "MINUS": "-", "EQUAL": "=",
             "BACKSPACE": "Backspace", "ESCAPE": "Esc", "TAB": "Tab", "LEFT": "←", "RIGHT": "→", "UP": "↑", "DOWN": "↓",
             "SEMICOLON": ";", "APOSTROPHE": "'", "BACKSLASH": "\\", "BRACKETLEFT": "[", "BRACKETRIGHT": "]"}
    parts = keys.split(" + ")
    order = ["SUPER", "CTRL", "SHIFT", "ALT"]
    mods = [p for p in order if p in parts]
    rest = [p for p in parts if p not in order]
    return " + ".join(names.get(p, p if len(p) > 1 and not p.isalpha() else p.title() if len(p) > 1 else p) for p in mods + rest)


def human_key(keys):
    """False for switches, mouse buttons and raw keysyms nobody presses on purpose."""
    return not re.search(r"SWITCH:|MOUSE:|XF86|CODE:", keys)


def installed_at(pkg):
    """When pacman last installed or upgraded pkg, as a unix time (0 if unknown)."""
    code, stdout, _ = run(["pacman", "-Qi", pkg], timeout=10, env=dict(os.environ, LC_ALL="C"))
    m = re.search(r"^Install Date\s*:\s*(.+)$", stdout, re.M)
    if not m:
        return 0
    code, out2, _ = run(["date", "-d", m.group(1).strip(), "+%s"], timeout=5)
    return int(out2.strip()) if code == 0 and out2.strip().isdigit() else 0


# ---------------------------------------------------------------------------- pending updates

def checkupdates_db():
    # Our own copy of the sync databases. Sharing checkupdates' default (/tmp/checkup-db-$UID) with the
    # built-in update icon made one of the two fail when both checked at once, and the icon then hid.
    return os.path.join(CACHE_DIR, "checkup-db")


def pending_updates():
    """[(name, old, new)] from checkupdates, which syncs a private copy of the db (no root)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    code, stdout, stderr = run(["checkupdates", "--nocolor"], timeout=180,
                               env=dict(os.environ, CHECKUPDATES_DB=checkupdates_db()))
    # 0: updates, 2: none, anything else: failure.
    if code == 2:
        return [], ""
    if code != 0:
        return None, clip(stderr or "checkupdates failed", 200)
    rows = []
    for line in stdout.splitlines():
        m = re.match(r"^(\S+)\s+(\S+)\s+->\s+(\S+)", line.strip())
        if m:
            rows.append(m.groups())
    return rows, ""


def installed_version(pkg):
    code, stdout, _ = run(["pacman", "-Q", pkg], timeout=10)
    return stdout.split()[1] if code == 0 and len(stdout.split()) == 2 else ""


def omarchy_package_name():
    return "omarchy-dev" if installed_version("omarchy-dev") else "omarchy"


def git_plugin_updates():
    """Third-party plugins installed from git that have newer commits upstream."""
    found = []
    try:
        names = sorted(os.listdir(PLUGINS_DIR))
    except OSError:
        return found
    for name in names:
        d = os.path.join(PLUGINS_DIR, name)
        if not os.path.isdir(os.path.join(d, ".git")):
            continue
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        code, _, _ = run(["git", "-C", d, "fetch", "--quiet"], timeout=20, env=env)
        if code != 0:
            continue
        code, stdout, _ = run(["git", "-C", d, "rev-list", "--count", "HEAD..@{upstream}"], timeout=10)
        if code == 0 and stdout.strip().isdigit() and int(stdout.strip()) > 0:
            found.append({"id": name, "commits": int(stdout.strip())})
    return found


# ---------------------------------------------------------------------------- target packages

def package_url(pkg):
    db = checkupdates_db()
    if not os.path.isdir(db):
        return ""
    code, stdout, _ = run(["pacman", "-Sp", "--nodeps", "--nodeps", "--dbpath", db, "--print-format", "%l", pkg], timeout=30)
    if code != 0:
        return ""
    url = stdout.strip().splitlines()[-1] if stdout.strip() else ""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("https", "file") or not parsed.path.endswith((".pkg.tar.zst", ".pkg.tar.xz")):
        return ""
    return url


def fetch_package(pkg, version):
    """Download pkg into the cache (reusing pacman's own cache when it has it). Returns a path."""
    pkg_dir = os.path.join(CACHE_DIR, "packages")
    os.makedirs(pkg_dir, exist_ok=True)
    for cache in ("/var/cache/pacman/pkg",):
        try:
            for f in os.listdir(cache):
                if f.startswith(f"{pkg}-{version}-") and f.endswith((".pkg.tar.zst", ".pkg.tar.xz")):
                    return os.path.join(cache, f)
        except OSError:
            pass
    url = package_url(pkg)
    if not url:
        raise RuntimeError(f"Could not find a download for {pkg} {version}")
    dest = os.path.join(pkg_dir, os.path.basename(urllib.parse.urlparse(url).path))
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return dest
    req = urllib.request.Request(url, headers={"User-Agent": "omarchy-preflight"})
    tmp = dest + ".part"
    size = 0
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp, open(tmp, "wb") as f:
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_PKG_BYTES:
                raise RuntimeError(f"{pkg} is larger than expected; stopped")
            f.write(chunk)
    os.replace(own_path(tmp), own_path(dest))
    return dest


def safe_members(tar, prefix):
    for m in tar.getmembers():
        name = m.name.lstrip("./")
        if not name.startswith(prefix):
            continue
        if m.issym() or m.islnk() or m.isdev():
            continue
        if ".." in name.split("/") or name.startswith("/"):
            continue
        yield m


def extract_tree(version_key, archives):
    """Unpack usr/share/omarchy from each archive into cache/tree-<version>. Returns its omarchy path."""
    root = os.path.join(CACHE_DIR, f"tree-{version_key}")
    target = os.path.join(root, "usr", "share", "omarchy")
    marker = os.path.join(root, ".complete")
    if os.path.exists(marker):
        return target
    shutil.rmtree(own_path(root), ignore_errors=True)
    os.makedirs(root)
    for archive in archives:
        with tarfile.open(archive, "r:*") as tar:
            tar.extractall(root, members=list(safe_members(tar, "usr/share/omarchy/")), filter="data")
    open(marker, "w").close()
    # Keep only the two most recent trees.
    trees = sorted((d for d in os.listdir(CACHE_DIR) if d.startswith("tree-")),
                   key=lambda d: os.path.getmtime(os.path.join(CACHE_DIR, d)), reverse=True)
    for old in trees[2:]:
        shutil.rmtree(os.path.join(CACHE_DIR, old), ignore_errors=True)
    return target


# ---------------------------------------------------------------------------- shell API (plugins)

def qmldir_types(path):
    names = set()
    for line in read_text(path).splitlines():
        parts = line.split()
        if not parts or parts[0] in ("module", "#", "plugin", "import", "depends", "typeinfo"):
            continue
        if parts[0] == "singleton" and len(parts) >= 2:
            names.add(parts[1])
        elif len(parts) >= 3 and parts[2].endswith((".qml", ".js")):
            names.add(parts[0])
    return names


def shell_modules(omarchy):
    """{'qs.Ui': {types}, 'qs.Commons': {...}} for every qmldir in the shell tree."""
    mods = {}
    shell = os.path.join(omarchy, "shell")
    for dirpath, _, files in os.walk(shell):
        if "qmldir" in files:
            text = read_text(os.path.join(dirpath, "qmldir"))
            m = re.search(r"^module\s+(\S+)", text, re.M)
            if m:
                mods[m.group(1)] = qmldir_types(os.path.join(dirpath, "qmldir"))
    return mods


def i18n_keys(omarchy):
    data = read_json(os.path.join(omarchy, "default", "i18n", "en", "shell.json"), {})
    return set(data) if isinstance(data, dict) else set()


def first_party_sources(omarchy):
    """{plugin id: [entry file paths]} for built-in plugins, from their manifests."""
    found = {}
    base = os.path.join(omarchy, "shell", "plugins")
    for dirpath, _, files in os.walk(base):
        for f in files:
            if not f.endswith("manifest.json"):
                continue
            mpath = os.path.join(dirpath, f)
            m = read_json(mpath, {})
            pid = m.get("id") if isinstance(m, dict) else None
            if not pid:
                continue
            entries = [os.path.join(dirpath, v) for v in (m.get("entryPoints") or {}).values() if isinstance(v, str)]
            if f == "manifest.json":
                # A plugin folder: every source file in it belongs to the plugin.
                entries = [os.path.join(dp, x) for dp, _, xs in os.walk(dirpath) for x in xs
                           if x.endswith((".qml", ".js"))]
            found[pid] = entries
    return found


def user_plugins():
    plugins = []
    try:
        names = sorted(os.listdir(PLUGINS_DIR))
    except OSError:
        return plugins
    listed = {p.get("id"): p for p in shell_plugin_list()}
    for name in names:
        d = os.path.join(PLUGINS_DIR, name)
        manifest = read_json(os.path.join(d, "manifest.json"), None)
        if not isinstance(manifest, dict):
            continue
        pid = manifest.get("id") or name
        info = listed.get(pid, {})
        plugins.append({
            "id": pid,
            "name": manifest.get("name") or pid,
            "dir": d,
            "enabled": bool(info.get("enabled", True)),
            "clonedFrom": info.get("clonedFrom") or manifest.get("clonedFrom") or "",
        })
    return plugins


def shell_plugin_list():
    code, stdout, _ = run(["omarchy-shell", "shell", "listPlugins"], timeout=10)
    if code != 0:
        code, stdout, _ = run(["omarchy", "plugin", "list", "--json"], timeout=20)
    try:
        data = json.loads(stdout)
        return data if isinstance(data, list) else []
    except ValueError:
        return []


def source_files(d, exts=(".qml", ".js")):
    for dirpath, dirnames, files in os.walk(d):
        dirnames[:] = [x for x in dirnames if x not in (".git", "node_modules", "vendor", "tests", "__pycache__")]
        for f in files:
            if f.endswith(exts):
                yield os.path.join(dirpath, f)


def check_plugins(old, new):
    old_mods, new_mods = shell_modules(old), shell_modules(new)
    removed_types = {}
    for mod, types in old_mods.items():
        gone = types - new_mods.get(mod, set())
        if gone:
            removed_types[mod] = gone
    removed_mods = set(old_mods) - set(new_mods)
    removed_keys = i18n_keys(old) - i18n_keys(new)
    old_fp, new_fp = first_party_sources(old), first_party_sources(new)

    items, fine = [], []
    for p in user_plugins():
        problems, gone_strings = [], []
        for path in source_files(p["dir"]):
            text = read_text(path)
            rel = os.path.relpath(path, p["dir"])
            imports = set(re.findall(r"^\s*import\s+(qs\.[\w.]+)", text, re.M))
            for mod in sorted(imports & removed_mods):
                problems.append(f"{rel} imports {mod}, which this update removes")
            for mod in sorted(imports):
                for t in sorted(removed_types.get(mod, ())):
                    if re.search(rf"(?<![\w.]){re.escape(t)}\s*(\{{|\.)", text):
                        problems.append(f"{rel} uses {t}, which {mod} no longer has")
            for key in sorted(set(re.findall(r"I18n\.tn?\(\s*\"([^\"]+)\"", text)) & removed_keys):
                gone_strings.append(f'{rel} reads the Omarchy string "{key}", which is gone')
        if problems and p["id"] == PLUGIN_ID:
            items.append(item("high", "Preflight itself needs an update first",
                              "This release removes a part of the Omarchy shell that Preflight uses. If you update "
                              "first, Preflight won't load afterwards, so you won't get its after-update check or any "
                              "notifications from it.",
                              "Update Preflight now, then come back here. If there's no fix yet, you can still update: "
                              "Omarchy's update doesn't depend on Preflight, and Preflight comes back once it's fixed.",
                              f"omarchy plugin update {p['id']}",
                              f"{p['id']}: " + "; ".join(problems[:4]) + (f" (+{len(problems) - 4} more)" if len(problems) > 4 else "")))
        elif problems:
            items.append(item("high", f"{p['name']} will stop working",
                              "This plugin uses a part of the Omarchy shell that the update removes. When the shell "
                              "can't load a plugin it leaves it out, so whatever it adds (an icon, a panel) disappears.",
                              "Check for a newer version of the plugin first. If there isn't one yet, you can still "
                              "update: the rest of Omarchy is unaffected, and the plugin comes back once its author "
                              "fixes it.",
                              f"omarchy plugin update {p['id']}",
                              f"{p['id']}: " + "; ".join(problems[:4]) + (f" (+{len(problems) - 4} more)" if len(problems) > 4 else "")))
        elif gone_strings:
            items.append(item("warn", f"{p['name']} may show odd labels",
                              "It uses a few of Omarchy's built-in texts that the update renames, so you may see "
                              "placeholder words like \"power.chargeCycles\" where a label used to be. It keeps working.",
                              "Nothing urgent. A plugin update will fix it.", f"omarchy plugin update {p['id']}",
                              f"{p['id']}: " + "; ".join(gone_strings[:4])))
        else:
            fine.append(p["name"])
        src = p["clonedFrom"]
        if src and src in old_fp and src in new_fp:
            changed = []
            old_by_name = {os.path.basename(x): x for x in old_fp[src]}
            for nf in new_fp[src]:
                of = old_by_name.get(os.path.basename(nf))
                if of and file_digest(of) != file_digest(nf):
                    changed.append(os.path.basename(nf))
            if changed:
                items.append(item("warn", f"Your customized {src} won't get this release's fixes",
                                  f"{p['name']} is your own copy of Omarchy's built-in {src}. The update improves the "
                                  "built-in one, but copies are never touched, so yours stays as it is.",
                                  "Nothing to do if it works for you. To start over from the new version, clone it "
                                  "again (your copy is replaced).",
                                  f"omarchy plugin clone {src}",
                                  f"{p['id']} cloned from {src}; changed upstream: {', '.join(sorted(changed)[:6])}"))
    if fine:
        items.append(item("ok", f"Should keep working: {listing(fine)}", "",
                          "Nothing to do."))
    sec = section("plugins", "Your plugins", items,
                  plural(len(fine), "plugin checked, all fine", "plugins checked, all fine") if fine else "No plugins installed",
                  explain="Plugins add icons, panels and features to the Omarchy shell. Preflight reads each one and "
                          "checks whether it uses anything this release removes.")
    sec["removedApi"] = sorted(f"{m}.{t}" for m, ts in removed_types.items() for t in ts)[:40]
    return sec


# ---------------------------------------------------------------------------- keybindings

# o.bind("SUPER + X", "Description", ...), also "SUPER + " .. keyboard.key("SLASH") and "SUPER + " .. local_var
# where the local was set from keyboard.key(...). Any other computed key is skipped.
BIND_RE = re.compile(
    r"\b(o\.bind|o\.rebind|hl\.bind|hl\.unbind)\(\s*\"([^\"]+)\""
    r"(?:\s*\.\.\s*(?:keyboard\.key\(\s*\"(\w+)\"\s*\)|(\w+)))?"
    r"\s*(?:,\s*(?:\"([^\"]*)\"(?!\s*\.\.)|nil)|\))?")
KEY_LOCAL_RE = re.compile(r"\blocal\s+(\w+)\s*=\s*keyboard\.key\(\s*\"(\w+)\"\s*\)")
# X keycodes Omarchy writes as code:N, by their US key names.
KEYCODES = {"10": "1", "11": "2", "12": "3", "13": "4", "14": "5", "15": "6", "16": "7", "17": "8", "18": "9",
            "19": "0", "20": "MINUS", "21": "EQUAL", "34": "BRACKETLEFT", "35": "BRACKETRIGHT", "47": "SEMICOLON",
            "48": "APOSTROPHE", "49": "GRAVE", "51": "BACKSLASH", "59": "COMMA", "60": "PERIOD", "61": "SLASH"}


def find_binds(text):
    """[(fn, keys, desc)] with keys None when they cannot be read statically."""
    text = strip_lua_comments(text)
    locals_ = dict(KEY_LOCAL_RE.findall(text))
    found = []
    for fn, keys, kbkey, var, desc in BIND_RE.findall(text):
        if kbkey:
            keys = keys + kbkey
        elif var:
            if var not in locals_:
                continue
            keys = keys + locals_[var]
        if keys.rstrip().endswith("+"):
            continue
        found.append((fn, keys, desc))
    return found
MODS = {"SUPER", "SHIFT", "CTRL", "CONTROL", "ALT", "META", "MOD", "MOD4", "WIN"}


def norm_keys(keys):
    parts = [p.strip().upper() for p in re.split(r"[+\s]+", keys) if p.strip()]
    parts = ["CTRL" if p == "CONTROL" else ("SUPER" if p in ("MOD", "MOD4", "WIN", "META") else p) for p in parts]
    parts = [KEYCODES.get(p[5:], p) if p.startswith("CODE:") else p for p in parts]
    mods = sorted(p for p in parts if p in MODS)
    rest = [p for p in parts if p not in MODS]
    return " + ".join(mods + rest)


def strip_lua_comments(text):
    return re.sub(r"--[^\n]*", "", text)


def default_bindings(omarchy):
    """{normalized keys: description} for every binding Omarchy sets by default."""
    binds = {}
    base = os.path.join(omarchy, "default", "hypr")
    for dirpath, _, files in os.walk(base):
        for f in sorted(files):
            if not f.endswith(".lua"):
                continue
            for fn, keys, desc in find_binds(read_text(os.path.join(dirpath, f))):
                k = norm_keys(keys)
                if fn == "hl.unbind":
                    binds.pop(k, None)
                else:
                    binds[k] = desc or binds.get(k, "")
    return binds


def user_bindings():
    rows = []
    try:
        files = sorted(f for f in os.listdir(HYPR_DIR) if f.endswith(".lua"))
    except OSError:
        return rows, False
    defaults_off = False
    for f in files:
        text = read_text(os.path.join(HYPR_DIR, f))
        if re.search(r"omarchy_default_bindings\s*=\s*false", strip_lua_comments(text)):
            defaults_off = True
        for fn, keys, desc in find_binds(text):
            rows.append({"fn": fn, "keys": norm_keys(keys), "raw": keys, "desc": desc, "file": f})
    return rows, defaults_off


def check_bindings(old, new):
    old_b, new_b = default_bindings(old), default_bindings(new)
    mine, defaults_off = user_bindings()
    items = []
    mine_keys = {}
    for b in mine:
        mine_keys.setdefault(b["keys"], []).append(b)

    if not defaults_off:
        for keys, desc in sorted(new_b.items()):
            if keys in old_b:
                continue
            for b in mine_keys.get(keys, []):
                if b["fn"] in ("o.bind", "hl.bind"):
                    k = pretty_keys(keys)
                    items.append(item("high", f"{k} will do two things at once",
                                      f'You set {k} to "{b["desc"] or "your own action"}". The update also gives it a new '
                                      f'meaning, "{desc or "a new default"}", and both will happen when you press it.',
                                      f'Open ~/.config/hypr/{b["file"]} and change o.bind to o.rebind on the line for '
                                      f'"{b["raw"]}". That keeps yours and drops the new one.',
                                      f'omarchy launch editor ~/.config/hypr/{b["file"]}',
                                      f'{b["file"]}: o.bind("{b["raw"]}") vs new default "{desc}"',
                                      table([{"keys": k, "note": f'Yours: {b["desc"] or "your own action"}'},
                                            {"keys": k, "note": f'New: {desc or "a new default"}', "tag": "new"}])))
    for b in mine:
        if b["fn"] == "o.rebind" and b["keys"] in old_b and b["keys"] not in new_b:
            k = pretty_keys(b["keys"])
            items.append(item("high", f"Your shortcut {k} may stop working",
                              f"You replaced Omarchy's {k} shortcut with your own. The update removes the original, "
                              "and o.rebind only replaces shortcuts that exist.",
                              f'After updating, open ~/.config/hypr/{b["file"]} and change o.rebind to o.bind on that line.',
                              f'omarchy launch editor ~/.config/hypr/{b["file"]}',
                              f'{b["file"]}: o.rebind("{b["raw"]}"); default removed',
                              table([{"keys": k, "note": b["desc"] or "your own action"}])))
    for keys in sorted(old_b):
        if keys in mine_keys or not human_key(keys):
            continue
        k = pretty_keys(keys)
        if keys in new_b and old_b[keys] and new_b[keys] and old_b[keys] != new_b[keys]:
            if re.sub(r"\W", "", old_b[keys].lower()) == re.sub(r"\W", "", new_b[keys].lower()):
                continue
            items.append(item("warn", f"{k} will do something different",
                              f'Now: "{old_b[keys]}". After the update: "{new_b[keys]}".', "Nothing to do; just a heads-up.",
                              "", "", table([{"keys": k, "note": f"{old_b[keys]} → {new_b[keys]}"}])))
        elif keys not in new_b and not defaults_off:
            items.append(item("warn", f"{k} will stop working",
                              f'It does "{old_b[keys] or "something"}" today. The update removes that shortcut.',
                              "Nothing to do. If you use it, add it back yourself in ~/.config/hypr/bindings.lua.", "",
                              f"Removed default: {keys}", table([{"keys": k, "note": old_b[keys] or "", "tag": "removed"}])))
    added = sorted(k for k in new_b if k not in old_b and k not in mine_keys and human_key(k))
    if added and not defaults_off:
        items.append(item("info", plural(len(added), "new shortcut", "new shortcuts"), "",
                          "Nothing to do. Press Super + K any time to see every shortcut.", "",
                          "; ".join(f"{pretty_keys(k)}: {new_b[k]}" if new_b[k] else pretty_keys(k) for k in added[:10]),
                          table([{"keys": pretty_keys(k), "note": new_b[k]} for k in added], 10)))
    items.sort(key=lambda i: {"high": 0, "warn": 1, "info": 2, "ok": 3}[i["severity"]])
    if not any(i["severity"] in ("high",) for i in items):
        items.append(item("ok", "None of the shortcuts you set yourself are affected", "", "Nothing to do."))
    return section("keybindings", "Keyboard shortcuts", items, "Your own shortcuts are unaffected",
                   explain="Omarchy is driven by keyboard shortcuts (Super is the key with the Windows or ⌘ logo). "
                           "Preflight compares the new defaults with the ones you set yourself in ~/.config/hypr.")


# ---------------------------------------------------------------------------- migrations

def machine_profile():
    def sysread(p):
        return read_text(p, 256).strip()
    dmi = " ".join(sysread(f"/sys/class/dmi/id/{f}") for f in ("sys_vendor", "product_name", "product_family", "board_vendor", "board_name"))
    try:
        dmi += " " + read_text("/proc/device-tree/model", 256).replace("\x00", " ")
    except Exception:
        pass
    gpus = set()
    try:
        for card in os.listdir("/sys/class/drm"):
            v = sysread(f"/sys/class/drm/{card}/device/vendor")
            gpus.add({"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel"}.get(v, v))
    except OSError:
        pass
    cpu = ""
    for line in read_text("/proc/cpuinfo", 65536).splitlines():
        if line.startswith(("model name", "vendor_id", "Hardware")):
            cpu += " " + line.split(":", 1)[-1].strip()
    arch = os.uname().machine
    mem = re.search(r"MemTotal:\s+(\d+)", read_text("/proc/meminfo", 4096))
    mem_gib = int(mem.group(1)) / 1048576 if mem else 99
    words = (dmi + " " + cpu + " " + " ".join(gpus) + " " + arch).lower()
    if "apple" in words or "macbook" in words:
        words += " mac"
    return {"dmi": clip(dmi, 200), "gpus": sorted(g for g in gpus if g), "cpu": clip(cpu, 120), "arch": arch, "words": words,
            "memGiB": round(mem_gib, 1)}


def migration_scope(desc, profile):
    """'yours' (general or matches this machine), 'other' (for different hardware), or 'maybe'."""
    d = " " + desc.lower().replace("’", "'") + " "
    words = profile["words"]
    models = [w for w in MODEL_WORDS if w in d]
    if models:
        for w in models:
            w2 = w.strip()
            if w2 in ("amd gpu",):
                if "amd" in profile["gpus"]:
                    return "yours"
            elif w2 in ("intel gpu",):
                if "intel" in profile["gpus"]:
                    return "yours"
            elif w2 == "nvidia":
                if "nvidia" in profile["gpus"]:
                    return "yours"
            elif w2 in ("arm", "aarch64"):
                if profile["arch"] == "aarch64":
                    return "yours"
            elif w2.endswith("lake") or w2 == "lp-e core":
                if "intel" in words:
                    return "maybe"
            elif w2 == "intel macs":
                if "apple" in words and "intel" in words:
                    return "yours"
            elif w2 in words:
                return "yours"
        return "other"
    vendors = [w for w in VENDOR_WORDS if w in d]
    if vendors and not any(w.strip() in words for w in vendors):
        return "other"
    if "8 gib machines" in d:
        return "yours" if profile.get("memGiB", 99) <= 9 else "other"
    if any(w in d for w in MAYBE_WORDS):
        return "maybe"
    return "yours"


def plain_change(desc):
    """Omarchy writes changes as instructions ("Replace X with Y as the Z"); say what happens instead."""
    if desc.startswith("Replace "):
        parts = re.split(r",\s+and\s+(?=\S+(?: \S+){0,3} with )", desc[len("Replace "):])
        out = []
        for part in parts:
            m = re.match(r"^(.+?) with (.+?)(?: as (?:the|your) (.+))?$", part.strip())
            if not m:
                return desc
            old, new, role = m.groups()
            new = re.sub(r"^the ", "", new)
            out.append(f"{new} replaces {old}" + (f" as your {role}" if role else ""))
        return "; ".join(out)
    m = re.match(r"^Offer to switch the default browser from (.+?) to (.+)$", desc)
    if m:
        return f"You'll be offered a switch of your browser from {m.group(1)} to {m.group(2)} (you can say no)"
    # "Hide the dock until…" reads like an order to the reader; say who does it.
    if re.match(r"^(Hide|Move|Remove|Switch|Drop|Add|Turn|Disable|Enable|Put|Draw|Redraw|Start|Name|Open|Match|Show|Stop|Use|Set)\b", desc):
        return "The update will " + desc[0].lower() + desc[1:]
    return desc


def change_visual(desc):
    """The same changes plain_change describes, as before → after pairs the panel can draw."""
    swaps = []
    if desc.startswith("Replace "):
        for part in re.split(r",\s+and\s+(?=\S+(?: \S+){0,3} with )", desc[len("Replace "):]):
            m = re.match(r"^(.+?) with (.+?)(?: as (?:the|your) (.+))?$", part.strip())
            if not m:
                return None
            old, new, role = m.groups()
            olds = [x for x in re.split(r",\s*|\s+and\s+", old) if x][:4]
            new = re.sub(r"^the ", "", new)
            swaps.append({"from": olds, "to": new, "role": role or role_for(new, olds)})
        return {"kind": "swap", "swaps": swaps}
    m = re.match(r"^Offer to switch the default browser from (.+?) to (.+)$", desc)
    if m:
        return {"kind": "swap", "swaps": [{"from": [m.group(1)], "to": m.group(2), "role": "browser, if you say yes"}]}
    return None


PKG_NAME = re.compile(r"^[a-z0-9][a-z0-9@._+-]*$")


def _shell_lines(text):
    """The script's commands, one logical line each: comments dropped, backslash continuations joined."""
    lines = []
    for raw in text.replace("\\\n", " ").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def _tokens(line):
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars=";&|()<>")
        lex.whitespace_split = True
        lex.commenters = "#"
        return list(lex)
    except ValueError:  # unbalanced quotes on one line of a multi-line string: not a command we can read
        return []


def _script_variables(lines):
    """What each shell variable in a migration can hold, as raw words: from for-loops, array literals
    (name=(...), name+=(...)), plain assignments and mapfile. Values stay raw ("$pkg", "nautilus") and are
    resolved later, so a list built in a loop (targets+=("$pkg") inside "for pkg in a b") resolves to a and b."""
    sources = {}
    for line in lines:
        for m in re.finditer(r"\bfor\s+(\w+)\s+in\s+([^;]+?)\s*(?:;|$)", line):
            sources.setdefault(m.group(1), []).extend(_tokens(m.group(2)))
        for m in re.finditer(r"(?:^|[\s;(&|])(\w+)\+?=\(([^)]*)\)", line):
            sources.setdefault(m.group(1), []).extend(_tokens(m.group(2)))
        m = re.match(r"^(?:local\s+|declare\s+\S+\s+)?(\w+)=(?!\()(.*)$", line)
        if m:
            # name=$(... "$other" ...) or name="$other": it can hold what the variables it reads hold.
            sources.setdefault(m.group(1), []).extend("$" + v for v in re.findall(r"\$\{?(\w+)", m.group(2)))
        m = re.search(r"\bmapfile\s+(?:-\w+\s+)*(\w+)\s*<<<\s*\"?\$\{?(\w+)", line)
        if m:
            sources.setdefault(m.group(1), []).append("$" + m.group(2))
    return sources


def _resolve(word, sources, depth=0):
    """Package names a word can stand for: itself when literal, or what its variable can hold."""
    m = re.fullmatch(r"\$\{?(\w+)(?:\[[@*]\])?\}?", word)
    if not m:
        return {word} if PKG_NAME.match(word) else set()
    if depth > 6:
        return set()
    out = set()
    for w in sources.get(m.group(1), []):
        out |= _resolve(w, sources, depth + 1)
    return out


def package_changes(text):
    """(added, removed, cascade) package names in a migration script. Removals are omarchy-pkg-drop/remove and
    pacman -R in any form (sudo, -Rn, -Rns, -Rc), including lists built earlier in the script. Dry runs
    (--print) and commands quoted inside echo messages are not removals. cascade is True when the script
    removes with -c, which also takes whatever depends on the named packages."""
    lines = _shell_lines(text)
    sources = _script_variables(lines)
    added, removed, cascade = set(), set(), False
    for line in lines:
        toks = _tokens(line)
        for i, t in enumerate(toks):
            if t in ("omarchy-pkg-add", "omarchy-pkg-drop", "omarchy-pkg-remove"):
                kind, args = ("add" if t.endswith("add") else "drop"), toks[i + 1:]
            elif t == "pacman" and i + 1 < len(toks) and re.fullmatch(r"-R\w*|--remove", toks[i + 1]):
                kind, args = "drop", toks[i + 2:]
                if "c" in toks[i + 1][2:] or "--cascade" in args:
                    cascade = True
            else:
                continue
            words = []
            for a in args:
                if a in (";", "&", "&&", "|", "||", ")", "(", "<", ">", ">>") or re.fullmatch(r"\d?>.*|&>.*", a):
                    break
                words.append(a)
            if kind == "drop" and any(w in ("--print", "-p") or re.fullmatch(r"-\w*p\w*", w) for w in words):
                continue  # a dry run: lists what would go, removes nothing
            names = set()
            for w in words:
                if not w.startswith("-"):
                    names |= _resolve(w, sources)
            (added if kind == "add" else removed).update(names)
    return added, removed, cascade


def has_launcher_entry(pkg):
    """True for a package you'd open as an app: it installs an entry in the app launcher."""
    code, stdout, _ = run(["pacman", "-Qlq", pkg], timeout=10)
    return code == 0 and any(l.startswith("/usr/share/applications/") and l.endswith(".desktop") for l in stdout.splitlines())


def removal_cascade(packages):
    """Installed packages pacman -Rc would also remove along with these: what depends on them. A read-only dry
    run (--print) that needs no root and changes nothing."""
    if not packages:
        return set()
    code, stdout, _ = run(["pacman", "-Rc", "--print", "--print-format", "%n"] + list(packages), timeout=30)
    if code != 0:
        return set()
    return {l.strip() for l in stdout.splitlines() if PKG_NAME.match(l.strip())}


def plugins_calling(packages):
    """[(plugin name, program)] for user plugins whose code mentions a program from these packages."""
    programs = set()
    for pkg in packages:
        code, stdout, _ = run(["pacman", "-Qlq", pkg], timeout=10)
        for path in stdout.splitlines():
            if path.startswith("/usr/bin/") and not path.endswith("/"):
                programs.add(os.path.basename(path))
    hits = []
    for p in user_plugins():
        if p["id"] == PLUGIN_ID:
            continue
        found = None
        for path in source_files(p["dir"], (".qml", ".js", ".py", ".sh")):
            text = read_text(path, 1024 * 1024)
            for prog in sorted(programs):
                # As a command: a quoted argv element ("imv" / "/usr/bin/imv"), or a word that starts a shell command.
                if re.search(rf"[\"'](?:/usr/bin/)?{re.escape(prog)}[\"']\s*[,\]]|(?:^|[;&|]\s*|\bexec\s+){re.escape(prog)}\s", text, re.M):
                    found = prog
                    break
            if found:
                break
        if found:
            hits.append((p["name"], found))
    return hits


def check_migrations(new, profile):
    mdir = os.path.join(new, "migrations")
    try:
        done = set(os.listdir(MIGRATION_STATE))
    except OSError:
        done = set()
    try:
        files = sorted(f for f in os.listdir(mdir) if f.endswith(".sh"))
    except OSError:
        files = []
    pending = [f for f in files if f not in done]
    notice, looks, tuning, tools, other, maybe, skipped = [], [], [], [], [], [], 0
    adds, drops, cascades = set(), set(), set()
    for f in pending:
        text = read_text(os.path.join(mdir, f), 256 * 1024)
        m = re.search(r'^echo\s+"((?:[^"\\]|\\.)*)"', text, re.M)
        desc = (m.group(1).replace('\\"', '"') if m else f).strip()
        scope = migration_scope(desc, profile)
        if scope == "other":
            skipped += 1
            continue
        added, dropped, cascade = package_changes(text)
        adds.update(added)
        drops.update(dropped)
        cascades.update(dropped if cascade else ())
        if scope == "maybe":
            maybe.append(desc)
        elif NOTICE_RE.search(desc):
            notice.append(desc)
        elif LOOKS_RE.search(desc):
            looks.append(desc)
        elif TOOLS_RE.search(desc):
            tools.append(desc)
        elif TUNING_RE.search(desc):
            tuning.append(desc)
        else:
            other.append(desc)

    items = []
    removed = set(p for p in drops if installed_version(p))
    removed |= removal_cascade(sorted(cascades & removed))
    removed = sorted(removed)
    if removed:
        desc = package_descriptions(removed)
        users = plugins_calling(removed)
        # Apps you open (they have a launcher entry) first, then add-ons and libraries, so the title names
        # Nautilus rather than nautilus-python.
        apps = [p for p in removed if has_launcher_entry(p)]
        removed = apps + [p for p in removed if p not in apps]
        extras = len(removed) - len(apps)
        items.append(item("high" if users else "warn",
                          f"Removes {plural(len(removed), 'program', 'programs')} you have: {listing(removed, 4)}",
                          (f"Your plugin {users[0][0]} uses {users[0][1]}, so it will stop working properly. " if users else "")
                          + "Omarchy's own apps take their place."
                          + (f" {plural(extras, 'is an add-on or library', 'are add-ons or libraries')} that went with them."
                             if apps and extras else ""),
                          "If you use any of them, reinstall them after updating. Otherwise nothing to do.",
                          "omarchy pkg add " + " ".join(removed),
                          "Removed by: " + ", ".join(sorted(set(d for d in notice if any(r in d.lower() for r in removed))))[:400],
                          table([{"name": p, "note": desc.get(p, "").split(" (")[0]} for p in removed])))
    for d in notice:
        items.append(item("warn", plain_change(d), glossary_for(d), "Nothing to do; just a heads-up.", "",
                          f"Omarchy's description: {d}", change_visual(d)))
    if looks:
        items.append(item("warn", f"App icons, title bars and launchers look different ({len(looks)})",
                          "Icons are redrawn in your theme's colors, some apps get new title bars, and the app "
                          "launcher gains or loses a few entries.", "Nothing to do; just a heads-up.", "", "; ".join(looks)))
    groups = [
        (tuning, "Performance, power and boot tuning",
         "Changes to how memory, power, disks and booting work. You shouldn't notice anything except, hopefully, a "
         "snappier or longer-lasting machine."),
        (tools, "Developer tools and AI agents",
         "Changes to the coding agents and command-line tools Omarchy ships. You'll only notice these if you use them."),
        (other, "Other small fixes and additions", "Small fixes and new defaults, mostly invisible."),
        (maybe, "Changes for specific hardware",
         "These only act if your computer has the matching part (a particular Wi-Fi chip, controller or CPU "
         "generation); each one checks first."),
    ]
    for descs, title, plain in groups:
        if descs:
            items.append(item("info", f"{title} ({len(descs)})", plain, "Nothing to do.", "", "; ".join(descs)))
    new_pkgs = sorted(p for p in adds if not installed_version(p))
    if new_pkgs:
        desc = package_descriptions(new_pkgs, checkupdates_db())
        items.append(item("info", f"Installs {plural(len(new_pkgs), 'new program', 'new programs')}",
                          "Mostly the new Omarchy apps and what they need.",
                          "Nothing to do.", "",
                          "; ".join(f"{p}: {desc.get(p, '')}" for p in new_pkgs), chips(new_pkgs)))
    if skipped:
        items.append(item("ok", (f"{skipped} more are for other computers" if skipped > 1 else "1 more is for another computer")
                          + " and will skip this one",
                          "They target specific laptops (Snapdragon, Surface, ASUS, Apple and others).", "Nothing to do."))
    headline = (plural(len(notice), "change you'll notice", "changes you'll notice") if notice
                else ("Nothing you'll notice" if pending else "No changes to run"))
    sec = section("changes", "What changes on this computer", items, headline, headline,
                  explain="Every Omarchy update runs small scripts that adjust settings and swap apps. These are "
                          "the ones that apply to this computer, grouped by how much you'll notice them.")
    sec["counts"] = {"pending": len(pending), "notice": len(notice), "quiet": len(tuning) + len(tools) + len(other),
                     "maybe": len(maybe), "other": skipped}
    return sec


# ---------------------------------------------------------------------------- local edits, defaults

def edited_files():
    """{path: sha256} for files inside the omarchy packages that someone changed after installing them.
    Files Omarchy's own install or update rewrote within minutes of installing are left out: that was
    Omarchy, not you, and the update rewrites them again anyway."""
    found = {}
    for pkg in OMARCHY_PACKAGES:
        if not installed_version(pkg):
            continue
        since = installed_at(pkg)
        code, stdout, stderr = run(["pacman", "-Qkk", pkg], timeout=120)
        for line in (stdout + "\n" + stderr).splitlines():
            m = re.match(rf"^(?:warning:\s*)?{re.escape(pkg)}:\s+(/\S+)\s+\((.+)\)", line)
            if not m or not any(x in m.group(2) for x in ("SHA256", "Size mismatch")) or not os.path.isfile(m.group(1)):
                continue
            try:
                mtime = os.path.getmtime(m.group(1))
            except OSError:
                continue
            if since and since <= mtime <= since + 15 * 60:
                continue
            found[m.group(1)] = file_digest(m.group(1))
    return found


def backup_path(path):
    return os.path.join(EDITS_DIR, path.lstrip("/"))


def backup_edit(path):
    """Keep a copy of a hand-edited packaged file, so an update that replaces it loses nothing."""
    dest = backup_path(path)
    try:
        if os.path.getsize(path) > 4 * 1024 * 1024:
            return
        os.makedirs(os.path.dirname(own_path(dest)), exist_ok=True)
        shutil.copy2(path, own_path(dest))
    except OSError:
        pass


def check_local_edits(new=None):
    """Files changed inside the omarchy packages; the update puts the packaged copy back."""
    items = []
    for path in sorted(edited_files()):
        backup_edit(path)
        saved = backup_path(path).replace(HOME, "~")
        in_new = os.path.join(new, os.path.relpath(path, OMARCHY_PATH)) if new and path.startswith(OMARCHY_PATH + "/") else ""
        only_install = "/install/" in path or "/migrations/" in path
        items.append(item("info" if only_install else "warn",
                          f"A change to one of Omarchy's files will be undone: {os.path.basename(path)}",
                          "Someone (you, or a script you ran) changed this file after Omarchy installed it. Updates "
                          "always put Omarchy's own files back, so that change will stop having an effect. "
                          + ("This file is only used while installing Omarchy, so undoing it won't affect your "
                             "desktop. " if only_install else "")
                          + "Preflight has saved a copy of the changed file.",
                          "Nothing to do if you don't know why it was changed. If you changed it on purpose, redo "
                          "the change after updating, ideally somewhere updates don't touch (your ~/.config).",
                          f"diff {saved} {in_new}" if in_new and os.path.exists(in_new) else f"cat {saved}",
                          f"{path} differs from the omarchy package; copy at {saved}"))
    return section("patches", "Changes to Omarchy's own files", items, "None found",
                   explain="Omarchy's own files (in /usr/share/omarchy) are replaced on every update. Your settings "
                           "in ~/.config are never touched; this only covers changes made to Omarchy itself.")


def check_defaults(old, new):
    """Config templates that change upstream for files you have your own copy of."""
    untouched, edited = [], []
    base_old, base_new = os.path.join(old, "config"), os.path.join(new, "config")
    for dirpath, _, files in os.walk(base_new):
        for f in files:
            if f.endswith(".sample"):
                continue
            np = os.path.join(dirpath, f)
            rel = os.path.relpath(np, base_new)
            op = os.path.join(base_old, rel)
            mine = os.path.join(XDG_CONFIG, rel)
            if not os.path.isfile(mine) or not os.path.isfile(op) or file_digest(op) == file_digest(np):
                continue
            (untouched if file_digest(mine) == file_digest(op) else edited).append(rel)
    items = []
    if untouched:
        items.append(item("info", f"{plural(len(untouched), 'setting file has', 'setting files have')} a newer default you can take",
                          "You never changed " + ("it" if len(untouched) == 1 else "these") + ", but Omarchy doesn't "
                          "replace setting files on its own.",
                          "Nothing to do. If you want Omarchy's new version, refresh it after updating; your current "
                          "file is backed up first.",
                          f"omarchy refresh config {untouched[0]}",
                          "; ".join(f"omarchy refresh config {r}" for r in untouched), chips(untouched)))
    if edited:
        items.append(item("info", f"{plural(len(edited), 'setting file you changed keeps', 'setting files you changed keep')} your version",
                          "Omarchy improved its default for " + ("this file" if len(edited) == 1 else "these files")
                          + ", but yours has your own edits, so it stays exactly as it is.",
                          "Nothing to do. To see what Omarchy changed, compare after updating.",
                          f"diff ~/.config/{edited[0]} $OMARCHY_PATH/config/{edited[0]}",
                          "; ".join(f"diff ~/.config/{r} $OMARCHY_PATH/config/{r}" for r in edited), chips(edited)))
    return section("defaults", "Your settings files", items, "All up to date",
                   "Nothing changes; newer defaults available" if items else "All up to date",
                   explain="When you installed Omarchy it copied its settings into ~/.config. Updates never "
                           "overwrite those, so you keep your changes, and new defaults wait until you ask for them.")


# ---------------------------------------------------------------------------- core stack, rollback

def version_jump(old, new):
    """'rebuild', 'fix' or 'feature' for an upgrade from old to new (pacman version strings)."""
    o, n = upstream_version(old), upstream_version(new)
    if o == n:
        return "rebuild"
    on, nn = re.findall(r"\d+", o), re.findall(r"\d+", n)
    if on and nn and len(on[0]) == 8 and len(nn[0]) == 8:  # date versions, e.g. firmware 20261124
        return "feature"
    if len(on) >= 3 and len(nn) >= 3:
        return "feature" if on[:2] != nn[:2] else "fix"
    return "feature" if on[:1] != nn[:1] else "fix"


def check_core(rows, download=None):
    items = []
    restart = any(re.match(p, name) for name, _, _ in rows for p in RESTART_PATTERNS)
    if restart:
        items.append(item("warn", "Restart after updating",
                          "The Linux kernel or graphics drivers change, and they only take effect after a restart. "
                          "omarchy update asks you at the end.",
                          "Save your work before you start, and restart when it asks."))
    lines, tech = [], []
    big = 0
    for pattern, name, what in COMPONENTS:
        matches = [(n, o, v) for n, o, v in rows if re.match(pattern, n)]
        if not matches:
            continue
        _, old, new = matches[0]
        jumps = [version_jump(o, v) for _, o, v in matches]
        jump = "feature" if "feature" in jumps else ("fix" if "fix" in jumps else "rebuild")
        if jump == "rebuild":
            continue
        big += jump == "feature"
        lines.append({"name": name, "note": what, "tag": "bigger update" if jump == "feature" else ""})
        tech.append(f"{', '.join(n for n, _, _ in matches)} {upstream_version(old)} → {upstream_version(new)}"
                    f" ({'feature' if jump == 'feature' else 'fix'} release)")
    if lines:
        items.append(item("info", f"{plural(len(lines), 'core part', 'core parts')} of the system update"
                          + (f", {big} with bigger changes" if big else ""),
                          "",
                          "Nothing to do. If your screen, sound, Wi-Fi or sleep misbehaves afterwards, these are the "
                          "likely cause, and the snapshot can take you back.", "", "; ".join(tech), table(lines, 16)))
    size = ""
    if download:
        size = f", {download}"
    items.append(item("info", f"{plural(len(rows), 'package', 'packages')} update in total{size}",
                      "Most are apps and libraries getting routine fixes. The download happens at the start of the update.",
                      "Nothing to do. Plug in your laptop if you can; the update can take a while."))
    return section("core", "System updates", items, "", f"{len(rows)} packages" + (", restart needed" if restart else ""),
                   explain="Alongside Omarchy itself, the update brings new versions of the parts the whole system runs on.")


def check_rollback():
    items = []
    has_snapper = shutil.which("snapper") is not None
    configs = []
    try:
        configs = sorted(os.listdir("/etc/snapper/configs"))
    except OSError:
        pass
    ok = has_snapper and bool(configs)
    if not has_snapper:
        items.append(item("high", "There's no way to undo this update",
                          "Snapshots aren't set up on this computer (the snapper tool isn't installed), so if the "
                          "update goes wrong there's nothing to go back to.",
                          "Back up anything important before updating."))
    elif not configs:
        items.append(item("high", "There's no way to undo this update",
                          "The snapshot tool is installed but not set up, so the update can't save a copy of your "
                          "system before it starts.",
                          "Set up snapshots before updating (it takes a few seconds):",
                          'sudo bash -euo pipefail "$OMARCHY_PATH/install/config/snapper.sh"'))
    else:
        boot = shutil.which("limine-snapper-restore") is not None
        items.append(item("ok", "You can undo this update",
                          "Omarchy saves a snapshot of your system before it updates. "
                          + ("If something goes wrong, restart and pick the snapshot from the boot menu, or open "
                             "Preflight afterwards and choose Restore snapshot." if boot else
                             "If something goes wrong you can restore it with snapper."),
                          "Nothing to do.", "", f"snapper configs: {', '.join(configs)}"))
    sec = section("rollback", "Safety net", items, "")
    sec["headline"] = "Snapshot taken before updating" if ok else "No way to undo"
    sec["severity"] = "ok" if ok else "high"
    sec["explain"] = "What happens if the update goes wrong."
    return sec


# ---------------------------------------------------------------------------- GitHub (optional)

def github_get(path, params=None):
    url = f"https://api.github.com/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "omarchy-preflight", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        data = resp.read(MAX_API_BYTES + 1)
    if len(data) > MAX_API_BYTES:
        raise RuntimeError("response too large")
    return json.loads(data)


def tag_version(tag):
    return tag.lstrip("v").replace("-rc", "rc").replace("-beta", "beta")


def check_release_notes(current, target):
    """Highlights from the newest release (or RC) between the installed and target versions."""
    cur, tgt = upstream_version(current), upstream_version(target)
    try:
        releases = github_get(f"repos/{GITHUB_REPO}/releases", {"per_page": 30})
    except (OSError, ValueError, RuntimeError, urllib.error.URLError) as e:
        return section("notes", f"What's new in Omarchy {short_version(target)}",
                       [item("info", "Couldn't load the release notes", "Check your connection and press Check again.",
                             "", "", clip(str(e), 120))], "")
    url = f"https://github.com/{GITHUB_REPO}/releases"
    highlights, extra = [], []
    for r in releases if isinstance(releases, list) else []:
        tag = str(r.get("tag_name", ""))
        tv = tag_version(tag)
        if vercmp(tv, tag_version(cur)) <= 0 or vercmp(tv, tag_version(tgt)) > 0:
            continue
        if tag_version(tag) == tag_version(tgt):
            url = str(r.get("html_url") or url)
            m = re.search(r"\((https://omarchy\.org/news/[^)\s]+)\)", str(r.get("body", "")))
            if m:
                url = m.group(1)
        body = str(r.get("body", ""))[:200000]
        sect = re.search(r"^##\s+Highlights\s*$(.*?)(?=^##\s|\Z)", body, re.M | re.S)
        if sect and not highlights:
            for title, text in re.findall(r"^- \*\*(.+?):?\*\*:?\s*(.+)$", sect.group(1), re.M):
                highlights.append(item("info", title.rstrip(":"), text))
        for hdr in re.findall(r"^##\s+((?:Breaking|Upgrade|Heads[ -]up|Before you update|Known issues)[^\n]*)$(.*?)(?=^##\s|\Z)", body, re.M | re.S):
            for line in re.findall(r"^- (.+)$", hdr[1], re.M)[:8]:
                extra.append(item("warn", clip(re.sub(r"\*\*", "", line), 150), hdr[0]))
    items = extra + highlights
    sec = section("notes", f"What's new in Omarchy {short_version(target)}", items, "No notes found",
                  plural(len(highlights), "highlight", "highlights") + (f", {len(extra)} upgrade notes" if extra else ""),
                  explain="In the words of Omarchy's developers. The full notes are one click away (the link at the bottom).")
    sec["url"] = url
    return sec


def hardware_terms(profile):
    """What a hardware-specific issue search would send, as (what it is, the value). Read locally; sent only
    when hardwareLookups is on."""
    terms = []
    family = read_text("/sys/class/dmi/id/product_family", 128).strip()
    if family and family.lower() not in ("default string", "to be filled by o.e.m.", "system product name"):
        terms.append(("Your computer's model family", family))
    if "nvidia" in profile["gpus"]:
        terms.append(("Your graphics card maker", "NVIDIA"))
    if profile["arch"] == "aarch64":
        terms.append(("Your processor type", "aarch64"))
    return terms


def check_known_issues(target, profile, hardware=None):
    """Open Omarchy issues worth knowing about. By default the only search sent is a generic one for regressions
    in this release; your hardware is added to the search only when you opt in (hardwareLookups)."""
    hardware = CONFIG["hardwareLookups"] if hardware is None else hardware
    tgt = upstream_version(target)
    major_minor = ".".join(re.findall(r"\d+", tgt)[:2])
    terms = hardware_terms(profile)
    queries = [f'repo:{GITHUB_REPO} is:issue is:open in:title "{major_minor}" regression']
    if hardware:
        queries += [f'repo:{GITHUB_REPO} is:issue is:open "{value}"' for _, value in terms]
    seen, items = set(), []
    errors = 0
    for q in queries[:4]:
        try:
            res = github_get("search/issues", {"q": q, "sort": "updated", "order": "desc", "per_page": 6})
        except (OSError, ValueError, RuntimeError, urllib.error.URLError):
            errors += 1
            continue
        for it in (res.get("items") or [])[:6]:
            num = it.get("number")
            if not isinstance(num, int) or num in seen:
                continue
            seen.add(num)
            items.append(item("info", f"#{num} {it.get('title', '')}", "",
                              f"https://github.com/{GITHUB_REPO}/issues/{num}",
                              meta=f"{plural(it.get('comments', 0), 'comment', 'comments')} · last active "
                                   f"{str(it.get('updated_at', ''))[:10]}"))
    if errors == len(queries[:4]):
        items = [item("info", "Couldn't reach GitHub to look for known problems", "Check your connection and press Check again.")]
    items = items[:12]
    if terms and not hardware:
        items.append(item("info", "Also look for problems reported on computers like yours",
                          "Off until you turn it on. Turning it on adds only the values below to the GitHub search.",
                          "Nothing to do. If you want it, press Include my computer below, or run the command.",
                          f"python3 ~/.config/omarchy/plugins/{PLUGIN_ID}/backend/preflight.py set hardwareLookups true",
                          "Searches sent today: " + "; ".join(queries),
                          table([{"name": value, "note": label, "tag": "not sent"} for label, value in terms])))
    elif terms:
        items.append(item("info", "Searching for problems on computers like yours",
                          "You turned this on. The GitHub search includes only the values below.",
                          "Nothing to do. To stop, press Stop including my computer below, or run the command.",
                          f"python3 ~/.config/omarchy/plugins/{PLUGIN_ID}/backend/preflight.py set hardwareLookups false",
                          "Searches sent: " + "; ".join(queries),
                          table([{"name": value, "note": label, "tag": "sent"} for label, value in terms])))
    found = sum(1 for i in items if i["title"].startswith("#"))
    title = "Known problems on computers like yours" if hardware and terms else f"Known problems in Omarchy {major_minor}"
    sec = section("issues", title, items, "None reported",
                  plural(found, "open report", "open reports") if found else "None reported",
                  explain="Open bug reports on Omarchy's GitHub about regressions in this release"
                          + (", or that mention your computer" if hardware and terms else "")
                          + ". Other people reported them; they may already affect you today and aren't necessarily "
                          "caused by this update. Click one to read it, or to add a comment if it happens to you too.")
    sec["hardware"] = bool(hardware and terms)
    return sec


# ---------------------------------------------------------------------------- commands

def risk_of(sections):
    """high: something to do before updating. medium: changes you'll notice. low: nothing to see."""
    high = sum(1 for s in sections for i in s["items"] if i["severity"] == "high")
    warn = sum(1 for s in sections for i in s["items"] if i["severity"] == "warn")
    if high:
        return "high", high, warn
    return ("medium" if warn else "low"), high, warn


def download_size(rows):
    """'2.8 GB to download', not counting packages already in pacman's cache."""
    db = checkupdates_db()
    if not rows or not os.path.isdir(db):
        return ""
    code, stdout, _ = run(["pacman", "-Sup", "--dbpath", db, "--print-format", "%s %f"], timeout=60)
    if code != 0:
        return ""
    total = 0
    for line in stdout.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[0].isdigit() and not os.path.exists(os.path.join("/var/cache/pacman/pkg", parts[1])):
            total += int(parts[0])
    if total <= 0:
        return ""
    return f"{total / 1e9:.1f} GB to download" if total >= 1e9 else f"{max(1, round(total / 1e6))} MB to download"


def summarize(report, sections):
    """The overview: one verdict sentence, what to do first, what you'll notice, and the safety net."""
    first = [dict(i, section=s.get("title", "")) for s in sections for i in s["items"] if i["severity"] == "high"]
    order = ("changes", "plugins", "patches", "keybindings", "core")
    by_id = {s["id"]: s for s in sections}
    notice = [{"text": i.get("title", ""), **({"visual": i["visual"]} if (i.get("visual") or {}).get("kind") == "swap" else {})}
              for sid in order for i in by_id.get(sid, {"items": []})["items"] if i["severity"] == "warn"]
    risk = report.get("risk", "low")
    if risk == "high":
        verdict = f"Do {plural(len(first), 'thing', 'things')} before you update."
    elif risk == "medium":
        verdict = "Safe to update. A few things will look or work differently afterwards."
    else:
        verdict = "Safe to update. Nothing here needs your attention."
    core = next((s for s in sections if s["id"] == "core"), {"items": []})
    rollback = next((s for s in sections if s["id"] == "rollback"), None)
    return {
        "verdict": verdict,
        "before": [{"title": i.get("title", ""), "action": i.get("action", ""), "command": i.get("command", ""),
                    "section": i["section"]} for i in first][:8],
        "notice": notice[:10],
        "noticeMore": max(0, len(notice) - 10),
        "restart": any(i["title"] == "Restart after updating" for i in core["items"]),
        "download": next((i["title"].split(", ", 1)[1] for i in core["items"] if "update in total, " in i["title"]), ""),
        "undo": bool(rollback and rollback["severity"] == "ok"),
    }


def cmd_analyze():
    os.makedirs(CACHE_DIR, exist_ok=True)
    rows, err = pending_updates()
    if rows is None:
        return {"ok": False, "error": err}
    pkg = omarchy_package_name()
    current = installed_version(pkg)
    target = next((n for name, _, n in rows if name == pkg), "")
    report = {"version": VERSION, "generatedAt": int(time.time()), "current": current, "target": target,
              "pending": len(rows), "sections": []}
    profile = machine_profile()
    report["machine"] = {"model": profile["dmi"], "gpus": profile["gpus"], "arch": profile["arch"]}
    sections = []
    if target:
        archives = []
        for p in ((pkg,) + OMARCHY_PACKAGES[1:]):
            ver = next((n for name, _, n in rows if name == p), "") or installed_version(p)
            if not ver:
                continue
            if ver == installed_version(p):
                continue
            archives.append(fetch_package(p, ver))
        new = extract_tree(target, archives)
        # A package that is not updating (e.g. omarchy-settings already current) is read from the live tree.
        for sub in ("default", "config", "shell", "migrations"):
            if not os.path.isdir(os.path.join(new, sub)) and os.path.isdir(os.path.join(OMARCHY_PATH, sub)):
                os.symlink(os.path.join(OMARCHY_PATH, sub), own_path(os.path.join(new, sub)))
        sections.append(check_plugins(OMARCHY_PATH, new))
        sections.append(check_bindings(OMARCHY_PATH, new))
        sections.append(check_migrations(new, profile))
        sections.append(check_local_edits(new))
        sections.append(check_defaults(OMARCHY_PATH, new))
    sections.append(check_core(rows, download_size(rows)))
    if target and not NO_NETWORK:
        sections.append(check_known_issues(target, profile))
        sections.append(check_release_notes(current, target))
    sections.append(check_rollback())
    report["sections"] = sections
    report["risk"], report["blockers"], report["warnings"] = risk_of(sections)
    report["summary"] = summarize(report, sections)
    report["ok"] = True
    write_json(REPORT_PATH, report)
    return report


def summary_of(report):
    if not isinstance(report, dict) or not report.get("ok"):
        return None
    return {"target": report.get("target", ""), "risk": report.get("risk", ""), "blockers": report.get("blockers", 0),
            "warnings": report.get("warnings", 0), "generatedAt": report.get("generatedAt", 0)}


def cmd_status(fresh):
    cached = read_json(STATUS_PATH, {})
    if fresh or not cached or time.time() - cached.get("checkedAt", 0) > 3600:
        rows, err = pending_updates()
        pkg = omarchy_package_name()
        cached = {"checkedAt": int(time.time()), "error": err, "current": installed_version(pkg), "target": "",
                  "pending": 0, "plugins": []}
        if rows is not None:
            cached["pending"] = len(rows)
            cached["target"] = next((n for name, _, n in rows if name == pkg), "")
        cached["plugins"] = git_plugin_updates()
        write_json(STATUS_PATH, cached)
    status = dict(cached)
    status["current"] = installed_version(omarchy_package_name()) or status.get("current", "")
    report = read_json(REPORT_PATH, None)
    s = summary_of(report)
    status["report"] = s if s and s["target"] == status.get("target") and s["target"] else None
    status["verify"] = verify_after_update()
    refresh_baseline()
    status["config"] = CONFIG
    status["intro"] = intro_state()
    status["updating"] = update_running()
    status["ok"] = True
    return status


def take_baseline():
    plugins = [{"id": p.get("id"), "name": p.get("name") or p.get("id"), "enabled": bool(p.get("enabled"))}
               for p in shell_plugin_list() if not p.get("firstParty")]
    edits = edited_files()
    for path in edits:
        backup_edit(path)
    return {"at": int(time.time()), "version": installed_version(omarchy_package_name()), "plugins": plugins,
            "edits": edits, "report": summary_of(read_json(REPORT_PATH, None))}


def refresh_baseline():
    """Keep a "before" picture current, so an update started anywhere (the bar icon, the menu, a terminal)
    can be checked afterwards. It is only replaced while the installed version is unchanged, or once the
    post-update check for the new version has been written."""
    pre = read_json(PRE_UPDATE_PATH, None)
    now = installed_version(omarchy_package_name())
    if not now:
        return
    if isinstance(pre, dict) and pre.get("version") and pre["version"] != now:
        # Wait for the after-update check (or an hour, if it couldn't run) before moving on.
        v = read_json(VERIFY_PATH, None)
        if not (isinstance(v, dict) and v.get("to") == now and (v.get("final") or time.time() - v.get("at", 0) > 3600)):
            return
    if isinstance(pre, dict) and pre.get("version") == now and time.time() - pre.get("at", 0) < 3 * 3600:
        return
    write_json(PRE_UPDATE_PATH, take_baseline())


def cmd_begin_update():
    write_json(PRE_UPDATE_PATH, take_baseline())
    try:
        os.remove(VERIFY_PATH)
    except OSError:
        pass
    return {"ok": True}


def shell_log_errors(plugin_ids):
    """Recent QML errors in the running shell's log that point into a user plugin."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    base = os.path.join(runtime, "quickshell", "by-pid")
    logs = []
    try:
        for pid in os.listdir(base):
            p = os.path.join(base, pid, "log.log")
            if os.path.exists(p) and os.path.exists(f"/proc/{pid}"):
                logs.append(p)
    except OSError:
        pass
    found = {}
    for log in logs:
        text = read_text(log, 8 * 1024 * 1024)
        for line in text.splitlines()[-20000:]:
            if "/plugins/" not in line or not re.search(r"error|is not a type|not defined|failed|cannot", line, re.I):
                continue
            for pid in plugin_ids:
                if f"/plugins/{pid}/" in line:
                    found.setdefault(pid, clip(line, 240))
    return found


def snapshot_available():
    try:
        return shutil.which("snapper") is not None and bool(os.listdir("/etc/snapper/configs"))
    except OSError:
        return False


def update_running():
    """True while omarchy-update (or any pacman transaction) is still going. The shell restarts partway
    through an update, so the service waits for this before checking plugins."""
    code, _, _ = run(["pgrep", "-x", "omarchy-update"], timeout=5)
    return code == 0 or os.path.exists("/var/lib/pacman/db.lck")


def verify_after_update(force=False):
    now = installed_version(omarchy_package_name())
    cached = read_json(VERIFY_PATH, None)
    if not force and isinstance(cached, dict) and cached.get("to") == now and cached.get("final"):
        return None if cached.get("dismissed") else cached
    if not force and update_running():
        return None  # still updating: check once it's done
    pre = read_json(PRE_UPDATE_PATH, None)
    if not isinstance(pre, dict) or not pre.get("version") or not now or now == pre["version"]:
        return None
    listed = {p.get("id"): p for p in shell_plugin_list()}
    items = []
    ids = [p["id"] for p in pre.get("plugins", []) if p.get("id")]
    errors = shell_log_errors(ids)
    fine = []
    for p in pre.get("plugins", []):
        pid = p.get("id")
        if not pid or not p.get("enabled"):
            continue
        name = p.get("name") or pid
        now_p = listed.get(pid)
        if listed and not now_p:
            items.append(item("high", f"{name} is missing",
                              "This plugin was installed before the update and isn't anymore.",
                              "Reinstall it the way you first installed it (usually omarchy plugin add with its "
                              "address on GitHub).", "", f"plugin id {pid}; not in omarchy plugin list"))
        elif now_p and not now_p.get("enabled"):
            items.append(item("high", f"{name} was turned off",
                              "It was on before the update. Omarchy turns a plugin off when it can't load it.",
                              "Turn it back on. If it turns off again, it needs an update from its author.",
                              f"omarchy plugin enable {pid}", f"plugin id {pid}"))
        elif pid in errors:
            items.append(item("high", f"{name} has stopped working properly",
                              "The Omarchy shell reported errors loading this plugin after the update, so some or all "
                              "of what it adds may be missing.",
                              "Update the plugin; its author may already have a fix. If that doesn't help, turn it off "
                              f"(omarchy plugin disable {pid}) until there is one, or restore the snapshot.",
                              f"omarchy plugin update {pid}", errors[pid]))
        else:
            fine.append(name)
    for path, digest in sorted((pre.get("edits") or {}).items()):
        if not os.path.isfile(path) or file_digest(path) == digest:
            continue
        saved = backup_path(path)
        has_copy = os.path.isfile(saved) and file_digest(saved) == digest
        items.append(item("warn", f"A change to one of Omarchy's files was undone: {os.path.basename(path)}",
                          "The update put Omarchy's own version of this file back, as updates always do. "
                          + ("Preflight kept a copy of the changed version." if has_copy else ""),
                          "Nothing to do unless you made that change on purpose; then compare the two and redo it.",
                          f"diff {saved.replace(HOME, '~')} {path}" if has_copy else "",
                          f"{path}; saved copy {saved}"))
    if not listed:
        items.append(item("info", "Couldn't ask the shell which plugins are loaded",
                          "The shell may still have been starting.", "Open Preflight again in a minute.",
                          "omarchy-shell shell listPlugins failed"))
    if fine:
        items.append(item("ok", f"Still working: {listing(fine)}", "", "Nothing to do."))
    ok = not any(i["severity"] == "high" for i in items)
    try:
        configs = os.listdir("/etc/snapper/configs")
    except OSError:
        configs = []
    restore_note = ("Your system and apps go back to how they were before the update. "
                    + ("Your documents and other files in your home folder are not part of the snapshot, so they stay as they are."
                       if "home" not in configs else "Your home folder has snapshots too; pick only the system one to keep your recent files."))
    result = {"from": pre["version"], "to": now, "at": int(time.time()), "items": items, "ok": ok,
              "canRestore": (not ok) and snapshot_available(), "restoreNote": restore_note, "dismissed": False, "final": True,
              "notified": bool(isinstance(cached, dict) and cached.get("to") == now and cached.get("notified"))}
    write_json(VERIFY_PATH, result)
    return result


def cmd_dismiss_verify():
    v = read_json(VERIFY_PATH, None)
    if isinstance(v, dict):
        v["dismissed"] = True
        write_json(VERIFY_PATH, v)
    return {"ok": True}


# ---------------------------------------------------------------------------- notifications

def short_version(v):
    return re.sub(r"\.0$", "", upstream_version(v)) if v else ""


def risk_message(report):
    """(headline, body) for the "update is ready" notification: the verdict and the one thing that matters most."""
    target = short_version(report.get("target", ""))
    summary = report.get("summary") or summarize(report, report.get("sections", []))
    headline = f"Omarchy {target} is ready to install"
    # Notifications show about two lines, so: the verdict, a count, and where to click.
    if summary["before"]:
        n = len(summary["before"])
        body = f"Do {plural(n, 'thing', 'things')} first. Click to see what."
    elif summary["notice"]:
        n = len(summary["notice"]) + summary.get("noticeMore", 0)
        body = f"Safe to update. {plural(n, 'thing', 'things')} will look or work differently; click to see."
    else:
        body = "Safe to update. Nothing on this computer needs your attention."
    return headline, body


def send_notification(urgency, headline, body, payload):
    """Desktop notification that opens the panel. Silent when Preflight runs against a test cache
    (PREFLIGHT_CACHE_DIR) or with PREFLIGHT_NO_NOTIFY=1, so simulations never reach the real desktop."""
    if os.environ.get("PREFLIGHT_NO_NOTIFY") or os.environ.get("PREFLIGHT_CACHE_DIR"):
        return 0, ""
    code, _, err = run(["omarchy-notification-send", "--app-name", "Preflight", "-g", "\U000F05D5", "-u", urgency,
                        headline, body, "--exec"] + SUMMON + [payload], timeout=10)
    return code, err


def after_message(v):
    to = short_version(v["to"])
    problems = [i for i in v["items"] if i["severity"] == "high"]
    if problems:
        # Name the problem; "something needs fixing" makes people guess.
        headline = (f"After updating to Omarchy {to}: {problems[0]['title']}" if len(problems) == 1
                    else f"After updating to Omarchy {to}: {len(problems)} plugins need attention")
        return headline, "critical", (f"{problems[0]['action']} Click for details"
                                      + (" or to go back to before the update." if v.get("canRestore") else "."))
    if any(i["severity"] == "warn" for i in v["items"]):
        return (f"Omarchy {to} is installed", "normal",
                "Your plugins all work. The update undid a change to one of Omarchy's own files; Preflight kept a copy.")
    return f"Omarchy {to} is installed", "low", "Everything Preflight checks came through: your plugins all still work."


def notify_after(v):
    """The after-update notification, once per update, whoever gets there first (the service or a hook)."""
    if not isinstance(v, dict) or not v.get("final") or v.get("notified"):
        return False
    headline, urgency, body = after_message(v)
    code, _ = send_notification(urgency, headline, body, '{"view":"after"}')
    if code == 0:
        v["notified"] = True
        write_json(VERIFY_PATH, v)
    return code == 0


def cmd_notify():
    """Notify once per change in (target, risk, blockers), and once after each update. Returns what it sent."""
    after = notify_after(read_json(VERIFY_PATH, None))
    report = read_json(REPORT_PATH, None)
    s = summary_of(report)
    status = read_json(STATUS_PATH, {})
    if not s or not s["target"] or s["target"] != status.get("target"):
        return {"ok": True, "sent": False, "after": after}
    key = {"target": s["target"], "risk": s["risk"], "blockers": s["blockers"]}
    if read_json(NOTIFIED_PATH, None) == key:
        return {"ok": True, "sent": False, "after": after}
    headline, body = risk_message(report)
    urgency = "normal" if s["risk"] == "high" else "low"
    code, err = send_notification(urgency, headline, body, "{}")
    if code != 0:
        return {"ok": False, "error": clip(err or "notification failed", 200)}
    write_json(NOTIFIED_PATH, key)
    return {"ok": True, "sent": True, "after": after, "headline": headline, "body": body}


# ---------------------------------------------------------------------------- after an update

def wait_for_shell(seconds):
    end = time.time() + seconds
    while time.time() < end:
        code, stdout, _ = run(["omarchy-shell", "shell", "ping"], timeout=5)
        if code == 0:
            return True
        time.sleep(1)
    return False


def cmd_post_update():
    """For a post-update hook you add yourself (see the README): prints the check in the update terminal.
    Without it, the service runs the same check once the update finishes."""
    # The update restarts the shell before migrations; give plugins a moment to load and log errors.
    if wait_for_shell(30):
        time.sleep(6)
    v = verify_after_update(force=True)
    refresh_status = cmd_status(True)  # the old report no longer applies; also refreshes the baseline
    del refresh_status
    if not v:
        print("Preflight: no Omarchy version change to check.")
        return 0
    to = short_version(v["to"])
    print()
    print(f"Preflight checked your computer after updating to Omarchy {to}:")
    for i in v["items"]:
        mark = {"high": "✗", "warn": "!", "ok": "✓"}.get(i["severity"], "·")
        print(f"  {mark} {i['title']}")
        if i["severity"] in ("high", "warn") and i.get("action"):
            print(f"      What to do: {i['action']}")
        if i["severity"] in ("high", "warn") and i.get("command"):
            print(f"      {i['command']}")
    if v.get("canRestore"):
        print("  If you'd rather go back: click Preflight's notification and choose Restore snapshot,")
        print("  or restart and pick the snapshot from before this update in the boot menu.")
    print()
    notify_after(v)
    return 0


# ---------------------------------------------------------------------------- ways in, added by you

# Preflight doesn't add itself to your menu or hooks: those are your files. The panel and README show these
# lines to paste yourself.
KEYBINDING = f'o.bind("SUPER + ALT + U", "Preflight", "omarchy-shell shell summon {PLUGIN_ID} {{}}")'
MENU_LINE = ('"update.preflight": {"icon":"\U000F05D5","label":"Preflight","description":"See what the next update changes here",'
             f'"action":"omarchy-shell shell summon {PLUGIN_ID} {{}}"}},')


def intro_state():
    state = read_json(INTRO_PATH, {}) or {}
    return {"seen": state.get("seen") is True, "keybinding": KEYBINDING, "bindingsPath": "~/.config/hypr/bindings.lua",
            "menuLine": MENU_LINE, "menuPath": "~/.config/omarchy/extensions/omarchy-menu.jsonc"}


def mark_intro(**fields):
    state = read_json(INTRO_PATH, {})
    state = state if isinstance(state, dict) else {}
    state.update(fields)
    write_json(INTRO_PATH, state)


def cmd_intro_seen():
    mark_intro(seen=True)
    return {"ok": True}


def cmd_welcome():
    """One notification, the first time the plugin runs. Never repeats."""
    if (read_json(INTRO_PATH, {}) or {}).get("welcomed"):
        return {"ok": True, "sent": False}
    code, err = send_notification("low", "Preflight is on",
                                  "You'll get a notification when an Omarchy update is ready, saying whether it's safe. "
                                  "Click to see how to open Preflight any time.", "{}")
    if code != 0:
        return {"ok": False, "error": clip(err or "notification failed", 200)}
    mark_intro(welcomed=True)
    return {"ok": True, "sent": True}


def cmd_set(key, value):
    """Save one of the panel's switches in Preflight's own state folder. ~/.config/omarchy/preflight.json is yours
    and is never written."""
    if key not in ("showTechnical", "autoAnalyze", "githubLookups", "hardwareLookups") or value not in ("true", "false"):
        return {"ok": False, "error": "usage: set showTechnical|autoAnalyze|githubLookups|hardwareLookups true|false"}
    cfg = read_json(SETTINGS_PATH, {})
    cfg = cfg if isinstance(cfg, dict) else {}
    cfg[key] = value == "true"
    write_json(SETTINGS_PATH, cfg)
    return {"ok": True}


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "status"
    try:
        if cmd == "status":
            out(cmd_status("--fresh" in argv))
        elif cmd == "analyze":
            out(cmd_analyze())
        elif cmd == "report":
            out(read_json(REPORT_PATH, {"ok": False, "error": "No report yet"}))
        elif cmd == "begin-update":
            out(cmd_begin_update())
        elif cmd == "dismiss-verify":
            out(cmd_dismiss_verify())
        elif cmd == "set" and len(argv) == 4:
            out(cmd_set(argv[2], argv[3]))
        elif cmd == "notify":
            out(cmd_notify())
        elif cmd == "welcome":
            out(cmd_welcome())
        elif cmd == "intro-seen":
            out(cmd_intro_seen())
        elif cmd in ("install", "uninstall", "setup-skip"):
            out({"ok": False, "error": "Removed in 0.4: Preflight no longer edits files outside its own folders. "
                                       "See the README to add or remove a menu entry or hook yourself."})
            return 2
        elif cmd == "post-update":
            return cmd_post_update()
        else:
            out({"ok": False, "error": f"unknown command {cmd}"})
            return 2
    except Exception as e:  # The UI shows this; never a traceback on stdout.
        out({"ok": False, "error": clip(f"{type(e).__name__}: {e}", 300)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
