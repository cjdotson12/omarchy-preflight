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
  post-update       Run by the post-update hook: check plugins and edits survived, notify, print a summary.
  install           Add the post-update hook and the Update > Preflight menu entry (idempotent).
  uninstall         Remove both.

Nothing here runs anything from the downloaded packages: they are unpacked into the cache and
read as text. The only network access is your configured pacman mirror (for the omarchy
packages) and, unless disabled, the public GitHub API for release notes and open issues.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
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
CONFIG_PATH = os.environ.get("PREFLIGHT_CONFIG") or os.path.join(XDG_CONFIG, "omarchy", "preflight.json")


def load_config():
    """Optional ~/.config/omarchy/preflight.json: {"checkHours": 6, "autoAnalyze": true, "githubLookups": true}."""
    cfg = {"checkHours": 6, "autoAnalyze": True, "githubLookups": True}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        user = {}
    if isinstance(user, dict):
        if isinstance(user.get("checkHours"), int) and 1 <= user["checkHours"] <= 48:
            cfg["checkHours"] = user["checkHours"]
        for k in ("autoAnalyze", "githubLookups"):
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
HOOKS_DIR = os.environ.get("PREFLIGHT_HOOKS_DIR") or os.path.join(XDG_CONFIG, "omarchy", "hooks")
MENU_PATH = os.environ.get("PREFLIGHT_MENU_PATH") or os.path.join(XDG_CONFIG, "omarchy", "extensions", "omarchy-menu.jsonc")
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


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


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


def item(severity, title, detail="", action=""):
    d = {"severity": severity, "title": clip(title, 160), "detail": clip(detail)}
    if action:
        d["action"] = clip(action, 200)
    return d


def section(sid, title, items, headline_ok, headline=None):
    order = {"high": 3, "warn": 2, "info": 1, "ok": 0}
    worst = max((order[i["severity"]] for i in items), default=0)
    severity = {3: "high", 2: "warn", 1: "info", 0: "ok"}[worst]
    if headline is None:
        n_high = sum(1 for i in items if i["severity"] == "high")
        n_warn = sum(1 for i in items if i["severity"] == "warn")
        headline = headline_ok if not items else (
            f"{n_high} will break" if n_high else (f"{n_warn} to review" if n_warn else f"{len(items)} noted"))
    extra = max(0, len(items) - MAX_ITEMS)
    items = items[:MAX_ITEMS]
    if extra:
        items.append(item("info", f"…and {extra} more"))
    return {"id": sid, "title": title, "severity": severity, "headline": clip(headline, 120), "items": items}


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
    os.replace(tmp, dest)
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
    shutil.rmtree(root, ignore_errors=True)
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

    items = []
    checked = 0
    for p in user_plugins():
        checked += 1
        label = p["name"] if p["name"] == p["id"] else f'{p["name"]} ({p["id"]})'
        problems = []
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
                problems.append(f'{rel} reads Omarchy string "{key}", which is gone (shows the raw key)')
        sev = "high" if any("removes" in x or "no longer has" in x for x in problems) else "warn"
        if problems:
            items.append(item(sev, f"{label} will break" if sev == "high" else f"{label} needs a look",
                              "; ".join(problems[:4]) + (f" (+{len(problems) - 4} more)" if len(problems) > 4 else ""),
                              "Update the plugin before updating Omarchy, or disable it if it has no fix yet."))
        src = p["clonedFrom"]
        if src and src in old_fp and src in new_fp:
            changed = []
            old_by_name = {os.path.basename(x): x for x in old_fp[src]}
            for nf in new_fp[src]:
                of = old_by_name.get(os.path.basename(nf))
                if of and file_digest(of) != file_digest(nf):
                    changed.append(os.path.basename(nf))
            if changed:
                items.append(item("warn", f"Your clone of {src} falls behind",
                                  f"This update changes {', '.join(sorted(changed)[:5])} in the built-in {src}. "
                                  f"Your clone {p['id']} keeps the old copy, so it misses those fixes.",
                                  f"Compare with $OMARCHY_PATH after updating, or re-clone with omarchy plugin clone {src}."))
    headline = f"{checked} checked, none affected" if checked else "No third-party plugins installed"
    sec = section("plugins", "Your plugins", items, headline)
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
                    items.append(item("high", f"{keys} now does two things",
                                      f'Omarchy adds "{desc or "a default"}" on {keys}, and your {b["file"]} binds it to '
                                      f'"{b["desc"] or "your own action"}". Hyprland fires both.',
                                      f'Change your o.bind to o.rebind in ~/.config/hypr/{b["file"]} to keep only yours.'))
    for b in mine:
        if b["fn"] == "o.rebind" and b["keys"] in old_b and b["keys"] not in new_b:
            items.append(item("warn", f"Your rebind of {b['keys']} has nothing to replace",
                              f"Omarchy no longer binds {b['keys']} by default, so o.rebind in {b['file']} may fail or do nothing.",
                              "Switch it to o.bind after updating."))
    untouched = set()
    for k in old_b:
        if k not in mine_keys:
            untouched.add(k)
    for keys in sorted(untouched):
        if keys in new_b and old_b[keys] and new_b[keys] and old_b[keys] != new_b[keys]:
            if re.sub(r"\W", "", old_b[keys].lower()) == re.sub(r"\W", "", new_b[keys].lower()):
                continue
            items.append(item("info", f"{keys} changes", f'"{old_b[keys]}" becomes "{new_b[keys]}".'))
        elif keys not in new_b and not defaults_off:
            items.append(item("info", f"{keys} is no longer bound", f'Was "{old_b[keys] or "a default"}".'))
    added = [k for k in new_b if k not in old_b and k not in mine_keys]
    if added and not defaults_off:
        sample = ", ".join(f"{k} ({new_b[k]})" if new_b[k] else k for k in sorted(added)[:6])
        items.append(item("info", f"{len(added)} new default shortcuts", sample + ("…" if len(added) > 6 else "")))
    items.sort(key=lambda i: {"high": 0, "warn": 1, "info": 2}[i["severity"]])
    sec = section("keybindings", "Keybindings", items, "No changes to your shortcuts")
    if items and all(i["severity"] == "info" for i in items):
        sec["headline"] = f"{len(items)} shortcut changes, no conflicts with yours"
    return sec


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


NOTABLE_RE = re.compile(r"\b(replace|remove|drop|switch|move|disable|turn off|swap|retire|hide|offer to|"
                        r"instead of|no longer|stop)\w*", re.I)


def plugins_calling(packages):
    """[(plugin id, program)] for user plugins whose code mentions a program from these packages."""
    programs = set()
    for pkg in packages:
        code, stdout, _ = run(["pacman", "-Qlq", pkg], timeout=10)
        for path in stdout.splitlines():
            if path.startswith("/usr/bin/") and not path.endswith("/"):
                programs.add(os.path.basename(path))
    hits = []
    for p in user_plugins():
        for path in source_files(p["dir"], (".qml", ".js", ".py", ".sh")):
            text = read_text(path, 1024 * 1024)
            for prog in sorted(programs):
                if re.search(rf"[\"'\s/]{re.escape(prog)}[\"'\s]", text):
                    hits.append((p["id"], prog))
                    break
            if hits and hits[-1][0] == p["id"]:
                break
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
    yours, maybe, other = [], [], 0
    adds, drops = set(), set()
    for f in pending:
        text = read_text(os.path.join(mdir, f), 256 * 1024)
        m = re.search(r'^echo\s+"((?:[^"\\]|\\.)*)"', text, re.M)
        desc = (m.group(1).replace('\\"', '"') if m else f).strip()
        scope = migration_scope(desc, profile)
        if scope == "other":
            other += 1
            continue
        for cmd, pk in re.findall(r"omarchy-pkg-(add|drop|remove)\s+([^\n;&|]+)", text):
            names = [x for x in pk.split() if re.match(r"^[a-z0-9][a-z0-9@._+-]*$", x)]
            (adds if cmd == "add" else drops).update(names)
        sev = "warn" if NOTABLE_RE.search(desc) else "info"
        (yours if scope == "yours" else maybe).append(item(sev, desc))
    notable = [i for i in yours if i["severity"] == "warn"]
    minor = [i for i in yours if i["severity"] == "info"]
    items = list(notable)
    if minor:
        items.append(item("info", f"Plus {len(minor)} smaller changes",
                          "; ".join(i["title"] for i in minor[:8]) + ("; …" if len(minor) > 8 else "")))
    if maybe:
        items.append(item("info", f"{len(maybe)} more depend on parts of your hardware",
                          "Each checks before it acts: " + "; ".join(i["title"] for i in maybe[:6])))
    removed_installed = sorted(p for p in drops if installed_version(p))
    if removed_installed:
        users = plugins_calling(removed_installed)
        detail = ("Your plugins call them: " + ", ".join(f"{pid} ({cmd})" for pid, cmd in users[:6]) + "."
                  if users else "None of your plugins call them, but your own scripts or habits might.")
        items.insert(0, item("high" if users else "warn", "Removes packages you have: " + ", ".join(removed_installed[:12]),
                             detail, "Reinstall the package yourself afterwards if you rely on it." if users else ""))
    new_pkgs = sorted(p for p in adds if not installed_version(p))
    if new_pkgs:
        items.insert(1 if removed_installed else 0,
                     item("info", f"Installs {len(new_pkgs)} new packages",
                          ", ".join(new_pkgs[:20]) + ("…" if len(new_pkgs) > 20 else "")))
    headline = (f"{len(notable)} notable, {len(yours) + len(maybe)} changes in all" if pending else "No migrations to run")
    if other:
        items.append(item("ok", f"{other} more are for other hardware and will skip this machine"))
    sec = section("changes", "What the update does to this machine", items, headline, headline)
    sec["counts"] = {"pending": len(pending), "yours": len(yours), "maybe": len(maybe), "other": other}
    return sec


# ---------------------------------------------------------------------------- local edits, defaults

def edited_files():
    """{path: sha256} for files inside the omarchy packages that differ from what pacman installed."""
    found = {}
    for pkg in OMARCHY_PACKAGES:
        if not installed_version(pkg):
            continue
        code, stdout, stderr = run(["pacman", "-Qkk", pkg], timeout=120)
        for line in (stdout + "\n" + stderr).splitlines():
            m = re.match(rf"^(?:warning:\s*)?{re.escape(pkg)}:\s+(/\S+)\s+\((.+)\)", line)
            if m and any(x in m.group(2) for x in ("SHA256", "Size mismatch")) and os.path.isfile(m.group(1)):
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
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
    except OSError:
        pass


def check_local_edits():
    """Files you changed inside the omarchy packages; the update puts the packaged copy back."""
    items, seen = [], set()
    for pkg in OMARCHY_PACKAGES:
        if not installed_version(pkg):
            continue
        code, stdout, stderr = run(["pacman", "-Qkk", pkg], timeout=120)
        for line in (stdout + "\n" + stderr).splitlines():
            m = re.match(rf"^(?:warning:\s*)?{re.escape(pkg)}:\s+(/\S+)\s+\((.+)\)", line)
            if not m:
                continue
            path, why = m.groups()
            if "Permission denied" in why or "Modification time mismatch" in why and "SHA256" not in why and "Size" not in why:
                continue
            if not any(x in why for x in ("SHA256", "Size mismatch", "No such file")):
                continue
            if path in seen:
                continue
            seen.add(path)
            missing = "No such file" in why
            if not missing:
                backup_edit(path)
            items.append(item("high" if not missing else "warn",
                              path.replace(OMARCHY_PATH, "$OMARCHY_PATH"),
                              "You deleted this packaged file; the update brings it back." if missing else
                              "You edited this packaged file; the update overwrites it with Omarchy's copy.",
                              "Preflight saved a copy in ~/.cache/omarchy-preflight/edits and tells you after the update if it was replaced."))
    return section("patches", "Your edits to Omarchy's own files", items, "No hand edits to overwrite")


def check_defaults(old, new):
    """Config templates that change upstream for files you have your own copy of."""
    items = []
    base_old, base_new = os.path.join(old, "config"), os.path.join(new, "config")
    for dirpath, _, files in os.walk(base_new):
        for f in files:
            np = os.path.join(dirpath, f)
            rel = os.path.relpath(np, base_new)
            op = os.path.join(base_old, rel)
            mine = os.path.join(XDG_CONFIG, rel)
            if not os.path.isfile(mine) or not os.path.isfile(op):
                continue
            if file_digest(op) == file_digest(np):
                continue
            same_as_old = file_digest(mine) == file_digest(op)
            items.append(item("info", f"~/.config/{rel}",
                              "Omarchy's template for this file changes. Yours is the old template, untouched, and stays as it is."
                              if same_as_old else
                              "Omarchy's template for this file changes. Yours has your own edits and stays as it is, so you won't get the new defaults.",
                              f"Compare later with: diff ~/.config/{rel} $OMARCHY_PATH/config/{rel}"))
    return section("defaults", "New defaults you won't get automatically", items, "Your config files match the new defaults")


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


def check_core(rows):
    items = []
    words = {"rebuild": "Rebuilt, same version.", "fix": "A bug-fix release.",
             "feature": "A feature release: new behavior, and new bugs, are most likely here."}
    for _, pattern, label in CORE_PACKAGES:
        matches = [(name, old, new) for name, old, new in rows if re.match(pattern, name)]
        if not matches:
            continue
        name, old, new = matches[0]
        jumps = [version_jump(o, n) for _, o, n in matches]
        jump = "feature" if "feature" in jumps else ("fix" if "fix" in jumps else "rebuild")
        o, n = upstream_version(old), upstream_version(new)
        title = f"{label}: {o} → {n}" if o != n else f"{label}: {o}"
        items.append(item("warn" if jump == "feature" else "info", title, words[jump]))
    items.sort(key=lambda i: 0 if i["severity"] == "warn" else 1)
    features = sum(1 for i in items if i["severity"] == "warn")
    return section("core", "Core system packages", items, "No core packages change",
                   (f"{features} feature releases among {len(rows)} updates" if features else
                    f"Only fixes among {len(rows)} updates") if items else f"{len(rows)} package updates, none core")


def check_rollback():
    items = []
    has_snapper = shutil.which("snapper") is not None
    configs = []
    try:
        configs = sorted(os.listdir("/etc/snapper/configs"))
    except OSError:
        pass
    if not has_snapper:
        items.append(item("high", "No snapshots: snapper is not installed",
                          "If this update breaks your system there is no one-step way back.",
                          "Back up anything important before updating."))
    elif not configs:
        items.append(item("high", "Snapper has no configs, so no snapshot will be taken",
                          "omarchy update will report the snapshot failed, and there is nothing to roll back to.",
                          'Set it up with: sudo bash -euo pipefail "$OMARCHY_PATH/install/config/snapper.sh"'))
    else:
        boot = shutil.which("limine-snapper-restore") is not None
        items.append(item("ok", f"omarchy update takes a snapshot first ({', '.join(configs)})",
                          "Pick it from the boot menu, or run omarchy snapshot restore, to roll back." if boot else
                          "Restore it with snapper if needed."))
    sec = section("rollback", "Rollback", items, "")
    sec["headline"] = "Snapshot will be taken" if configs and has_snapper else "No way to roll back"
    sec["severity"] = "ok" if configs and has_snapper else "high"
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
        return section("notes", "Release highlights", [item("info", "Could not load the release notes", clip(str(e), 120))], "")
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
    sec = section("notes", "Release highlights", items, "No notes found",
                  f"{len(highlights)} highlights" + (f", {len(extra)} upgrade notes" if extra else ""))
    sec["url"] = url
    return sec


def check_known_issues(target, profile):
    tgt = upstream_version(target)
    major_minor = ".".join(re.findall(r"\d+", tgt)[:2])
    terms = []
    family = read_text("/sys/class/dmi/id/product_family", 128).strip()
    if family and family.lower() not in ("default string", "to be filled by o.e.m.", "system product name"):
        terms.append(f'"{family}"')
    for g in profile["gpus"]:
        if g == "nvidia":
            terms.append("NVIDIA")
    if profile["arch"] == "aarch64":
        terms.append("aarch64")
    queries = [f"repo:{GITHUB_REPO} is:issue is:open {t}" for t in terms]
    queries.append(f'repo:{GITHUB_REPO} is:issue is:open in:title "{major_minor}" regression')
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
            reactions = (it.get("reactions") or {}).get("total_count", 0)
            items.append(item("warn" if reactions + int(it.get("comments") or 0) >= 5 else "info",
                              f"#{num} {it.get('title', '')}",
                              f"{it.get('comments', 0)} comments · updated {str(it.get('updated_at', ''))[:10]}",
                              f"https://github.com/{GITHUB_REPO}/issues/{num}"))
    if errors == len(queries[:4]):
        items = [item("info", "Could not reach GitHub to look for open issues", "")]
    hw = clip(family or profile["dmi"], 60)
    sec = section("issues", "Open issues that may affect you", items[:12], f"Nothing open matching {hw}",
                  f"{len(items[:12])} open, matching your hardware" if items else f"Nothing open matching {hw}")
    sec["hardware"] = hw
    return sec


# ---------------------------------------------------------------------------- commands

def risk_of(sections):
    high = sum(1 for s in sections for i in s["items"] if i["severity"] == "high")
    warn = sum(1 for s in sections for i in s["items"] if i["severity"] == "warn")
    if high:
        return "high", high, warn
    return ("medium" if warn >= 3 else "low"), high, warn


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
                os.symlink(os.path.join(OMARCHY_PATH, sub), os.path.join(new, sub))
        sections.append(check_plugins(OMARCHY_PATH, new))
        sections.append(check_bindings(OMARCHY_PATH, new))
        sections.append(check_migrations(new, profile))
        sections.append(check_local_edits())
        sections.append(check_defaults(OMARCHY_PATH, new))
    sections.append(check_core(rows))
    if target and not NO_NETWORK:
        sections.append(check_known_issues(target, profile))
        sections.append(check_release_notes(current, target))
    sections.append(check_rollback())
    report["sections"] = sections
    report["risk"], report["blockers"], report["warnings"] = risk_of(sections)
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
    status["ok"] = True
    return status


def take_baseline():
    plugins = [{"id": p.get("id"), "enabled": bool(p.get("enabled"))} for p in shell_plugin_list() if not p.get("firstParty")]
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
        # Wait for the hook's final check (or an hour, if the hook never ran) before moving on.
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


def verify_after_update(force=False):
    now = installed_version(omarchy_package_name())
    cached = read_json(VERIFY_PATH, None)
    if not force and isinstance(cached, dict) and cached.get("to") == now:
        return None if cached.get("dismissed") else cached
    pre = read_json(PRE_UPDATE_PATH, None)
    if not isinstance(pre, dict) or not pre.get("version") or not now or now == pre["version"]:
        return None
    listed = {p.get("id"): p for p in shell_plugin_list()}
    items = []
    ids = [p["id"] for p in pre.get("plugins", []) if p.get("id")]
    errors = shell_log_errors(ids)
    for p in pre.get("plugins", []):
        pid = p.get("id")
        if not pid or not p.get("enabled"):
            continue
        now_p = listed.get(pid)
        if listed and not now_p:
            items.append(item("high", f"{pid} is gone", "It was installed before the update."))
        elif now_p and not now_p.get("enabled"):
            items.append(item("high", f"{pid} was turned off", "It was on before the update."))
        elif pid in errors:
            items.append(item("high", f"{pid} has errors", errors[pid], "Update the plugin, or disable it until it is fixed."))
    for path, digest in sorted((pre.get("edits") or {}).items()):
        if not os.path.isfile(path) or file_digest(path) == digest:
            continue
        saved = backup_path(path)
        has_copy = os.path.isfile(saved) and file_digest(saved) == digest
        items.append(item("warn", f"Your edit to {path.replace(OMARCHY_PATH, '$OMARCHY_PATH')} was replaced",
                          f"The update put Omarchy's copy back. Yours is saved at {saved.replace(HOME, '~')}." if has_copy else
                          "The update put Omarchy's copy back.",
                          f"Compare them: diff {saved.replace(HOME, '~')} {path}" if has_copy else ""))
    if not listed:
        items.append(item("info", "Could not ask the shell which plugins are loaded", "Open Preflight again in a moment."))
    ok = not any(i["severity"] == "high" for i in items)
    if ok and not any(i["severity"] == "warn" for i in items):
        items.insert(0, item("ok", "Every plugin you had on is still on and loading cleanly"))
    result = {"from": pre["version"], "to": now, "at": int(time.time()), "items": items, "ok": ok,
              "canRestore": (not ok) and snapshot_available(), "dismissed": False, "final": force}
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
    """(headline, body) for a report, naming the most serious finding."""
    target = short_version(report.get("target", ""))
    by_id = {s.get("id"): s for s in report.get("sections", [])}

    def count(sid, sev="high"):
        return sum(1 for i in by_id.get(sid, {}).get("items", []) if i.get("severity") == sev)

    parts = []
    n = sum(1 for i in by_id.get("plugins", {}).get("items", []) if i.get("severity") == "high")
    if n:
        parts.append(f"{n} of your plugins will break" if n > 1 else "1 of your plugins will break")
    n = count("keybindings")
    if n:
        parts.append(f"{n} shortcut clashes" if n > 1 else "1 shortcut clash")
    n = count("patches")
    if n:
        parts.append(f"{n} of your edits to Omarchy files will be replaced" if n > 1 else "1 of your edits to Omarchy files will be replaced")
    if any(i.get("title", "").startswith("Removes packages") and i.get("severity") == "high"
           for i in by_id.get("changes", {}).get("items", [])):
        parts.append("it removes a program a plugin uses")
    if by_id.get("rollback", {}).get("severity") == "high":
        parts.append("no snapshot will be taken")
    headline = f"Omarchy {target} is ready"
    if parts:
        body = parts[0][0].upper() + parts[0][1:] + (f", and {len(parts) - 1} more" if len(parts) > 1 else "") + "."
    elif report.get("risk") == "medium":
        body = f"{report.get('warnings', 0)} changes on this machine worth a look first."
    else:
        body = "Nothing on this machine looks likely to break."
    return headline, body


def cmd_notify():
    """Notify once per change in (target, risk, blockers). Returns what it sent."""
    report = read_json(REPORT_PATH, None)
    s = summary_of(report)
    status = read_json(STATUS_PATH, {})
    if not s or not s["target"] or s["target"] != status.get("target"):
        return {"ok": True, "sent": False}
    key = {"target": s["target"], "risk": s["risk"], "blockers": s["blockers"]}
    if read_json(NOTIFIED_PATH, None) == key:
        return {"ok": True, "sent": False}
    headline, body = risk_message(report)
    urgency = "normal" if s["risk"] == "high" else "low"
    code, _, err = run(["omarchy-notification-send", "--app-name", "Preflight", "-g", "\U000F05D5", "-u", urgency,
                        headline, body, "--exec"] + SUMMON + ["{}"], timeout=10)
    if code != 0:
        return {"ok": False, "error": clip(err or "notification failed", 200)}
    write_json(NOTIFIED_PATH, key)
    return {"ok": True, "sent": True, "headline": headline, "body": body}


# ---------------------------------------------------------------------------- after an update (hook)

def wait_for_shell(seconds):
    end = time.time() + seconds
    while time.time() < end:
        code, stdout, _ = run(["omarchy-shell", "shell", "ping"], timeout=5)
        if code == 0:
            return True
        time.sleep(1)
    return False


def cmd_post_update():
    """Run by the post-update hook in the update terminal. Prints for the terminal, notifies for the desktop."""
    # The update restarts the shell before migrations; give plugins a moment to load and log errors.
    if wait_for_shell(30):
        time.sleep(6)
    v = verify_after_update(force=True)
    refresh_status = cmd_status(True)  # the old report no longer applies; also refreshes the baseline
    del refresh_status
    if not v:
        print("Preflight: no Omarchy version change to check.")
        return 0
    print(f"Preflight: checked Omarchy {short_version(v['from'])} → {short_version(v['to'])}")
    for i in v["items"]:
        mark = {"high": "✗", "warn": "!", "ok": "✓"}.get(i["severity"], "·")
        print(f"  {mark} {i['title']}")
    if v.get("canRestore"):
        print("  The snapshot taken before this update can be restored from the Preflight panel or the boot menu.")
    bad = sum(1 for i in v["items"] if i["severity"] == "high")
    replaced = sum(1 for i in v["items"] if i["severity"] == "warn")
    if bad:
        headline, body, urgency = f"Omarchy {short_version(v['to'])} broke something", \
            ((f"{bad} problems" if bad > 1 else "A problem") + " with your plugins. Open Preflight to see " + ("them" if bad > 1 else "it") + (" or roll back." if v.get("canRestore") else ".")), "critical"
    elif replaced:
        headline, body, urgency = f"Omarchy {short_version(v['to'])} is installed", \
            (f"It replaced {replaced} of your edited files. Your copies are saved." if replaced > 1 else
             "It replaced one of your edited files. Your copy is saved."), "normal"
    else:
        headline, body, urgency = f"Omarchy {short_version(v['to'])} is installed", "Every plugin you had on still loads.", "low"
    run(["omarchy-notification-send", "--app-name", "Preflight", "-g", "\U000F05D5", "-u", urgency, headline, body,
         "--exec"] + SUMMON + ['{"view":"after"}'], timeout=10)
    return 0


# ---------------------------------------------------------------------------- ways in: hook and menu

HOOK_NAME = "preflight"
HOOK_BODY = f"""#!/bin/bash
# Installed by the Preflight plugin ({PLUGIN_ID}). Checks that your plugins survived the update.
# Remove with: python3 ~/.config/omarchy/plugins/{PLUGIN_ID}/backend/preflight.py uninstall
backend="$HOME/.config/omarchy/plugins/{PLUGIN_ID}/backend/preflight.py"
[[ -f $backend ]] || exit 0
python3 "$backend" post-update || true
"""
MENU_ID = "update.preflight"
# Omarchy's menu reader only strips comments that fill a whole line, so the marker goes on its own line
# above what it marks; a comment after a value would make the whole file unreadable.
MENU_MARK = "  // added by Preflight: the next line (remove both, or run preflight.py uninstall)\n"
MENU_LINE = ('  "update.preflight": {"icon":"\U000F05D5","label":"Preflight","description":"See what the next update changes here",'
             f'"when":"[[ -d $HOME/.config/omarchy/plugins/{PLUGIN_ID} ]]",'
             f'"action":"omarchy-shell shell summon {PLUGIN_ID} {{}}"}},\n')


def strip_jsonc_comments(text):
    out, i, in_str = [], 0, False
    while i < len(text):
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < len(text):
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = len(text) if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = len(text) if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def install_menu():
    text = read_text(MENU_PATH) if os.path.exists(MENU_PATH) else "{\n}\n"
    if f'"{MENU_ID}"' in strip_jsonc_comments(text):
        return "present"
    code = strip_jsonc_comments(text).rstrip()
    close = text.rfind("}")
    if close < 0 or not code.endswith("}"):
        return "unreadable"
    # The last real entry needs a comma after it when it has none; a comma on its own line is valid JSONC
    # and avoids rewriting a line the user owns.
    body = code[:-1].rstrip()
    insert = MENU_MARK + "  ,\n" if body and body[-1] not in "{," else ""
    new = text[:close].rstrip("\n") + "\n" + insert + MENU_MARK + MENU_LINE + text[close:]
    os.makedirs(os.path.dirname(MENU_PATH), exist_ok=True)
    tmp = MENU_PATH + ".preflight.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, MENU_PATH)
    return "added"


def uninstall_menu():
    if not os.path.exists(MENU_PATH):
        return "absent"
    text = read_text(MENU_PATH)
    src = text.splitlines(keepends=True)
    lines, skip = [], False
    for l in src:
        if skip:
            skip = False
            continue
        if l.strip().startswith("// added by Preflight"):
            skip = True
            continue
        # Lines written by earlier versions carried the marker at the end.
        if "added by Preflight" in l and (f'"{MENU_ID}"' in l or l.strip().startswith(",")):
            continue
        lines.append(l)
    if len(lines) == len(src):
        return "absent"
    with open(MENU_PATH, "w", encoding="utf-8") as f:
        f.write("".join(lines))
    return "removed"


def install_hook():
    d = os.path.join(HOOKS_DIR, "post-update.d")
    path = os.path.join(d, HOOK_NAME)
    if read_text(path) == HOOK_BODY:
        return "present"
    os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(HOOK_BODY)
    os.chmod(path, 0o755)
    return "added"


def uninstall_hook():
    path = os.path.join(HOOKS_DIR, "post-update.d", HOOK_NAME)
    if os.path.isfile(path) and PLUGIN_ID in read_text(path):
        os.remove(path)
        return "removed"
    return "absent"


def cmd_install():
    return {"ok": True, "hook": install_hook(), "menu": install_menu()}


def cmd_uninstall():
    return {"ok": True, "hook": uninstall_hook(), "menu": uninstall_menu()}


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
        elif cmd == "notify":
            out(cmd_notify())
        elif cmd == "install":
            out(cmd_install())
        elif cmd == "uninstall":
            out(cmd_uninstall())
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
