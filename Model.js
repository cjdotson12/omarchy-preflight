// Pure helpers for Preflight's UI. No QML here, so tests/model_test.js can run them under node.
.pragma library

var MAX_STRING = 400
var MAX_SECTIONS = 16
var MAX_ITEMS = 61
var SEVERITIES = ["high", "warn", "info", "ok"]
var RISKS = ["high", "medium", "low"]

function str(v, limit) {
  var s = (v === undefined || v === null) ? "" : String(v)
  s = s.replace(/[\u0000-\u001f\u007f]/g, " ")
  var max = limit || MAX_STRING
  return s.length > max ? s.slice(0, max - 1) + "…" : s
}

function num(v) {
  var n = Number(v)
  return isFinite(n) ? n : 0
}

function oneOf(v, allowed, fallback) {
  return allowed.indexOf(v) >= 0 ? v : fallback
}

function lastJson(raw) {
  var lines = String(raw || "").split("\n")
  for (var i = lines.length - 1; i >= 0; i--) {
    var line = lines[i].trim()
    if (line.charAt(0) !== "{") continue
    try { return JSON.parse(line) } catch (e) { return null }
  }
  return null
}

// Only GitHub links from the omarchy repo, and omarchy.org news, are ever opened.
function safeUrl(u) {
  var s = str(u, 300)
  if (/^https:\/\/github\.com\/omacom\/omarchy\/(issues|releases|pull)(\/[\w.\-\/]*)?$/.test(s)) return s
  if (/^https:\/\/omarchy\.org\/news\/[\w.\-\/]+$/.test(s)) return s
  return ""
}

// The structured part of a finding, drawn instead of prose: before → after swaps, chips, or a small table.
function parseVisual(raw) {
  if (!raw || typeof raw !== "object") return null
  var more = Math.max(0, Math.floor(num(raw.more)))
  if (raw.kind === "swap" && Array.isArray(raw.swaps)) {
    var swaps = []
    for (var i = 0; i < Math.min(raw.swaps.length, 4); i++) {
      var w = raw.swaps[i]
      if (!w || typeof w !== "object") continue
      var from = []
      var fsrc = Array.isArray(w.from) ? w.from.slice(0, 4) : []
      for (var j = 0; j < fsrc.length; j++) from.push(str(fsrc[j], 40))
      swaps.push({ from: from, to: str(w.to, 40), role: str(w.role, 60) })
    }
    return swaps.length ? { kind: "swap", swaps: swaps, items: [], rows: [], more: 0 } : null
  }
  if (raw.kind === "chips" && Array.isArray(raw.items)) {
    var items = []
    for (var k = 0; k < Math.min(raw.items.length, 24); k++) items.push(str(raw.items[k], 40))
    return { kind: "chips", swaps: [], items: items, rows: [], more: more }
  }
  if (raw.kind === "rows" && Array.isArray(raw.rows)) {
    var rows = []
    for (var r = 0; r < Math.min(raw.rows.length, 16); r++) {
      var x = raw.rows[r]
      if (!x || typeof x !== "object") continue
      rows.push({ name: str(x.name, 40), keys: str(x.keys, 40), note: str(x.note, 120), tag: str(x.tag, 30) })
    }
    return { kind: "rows", swaps: [], items: [], rows: rows, more: more }
  }
  return null
}

// "Super + Ctrl + X" -> ["Super", "Ctrl", "X"]; "Super + Ctrl + Alt + ," keeps the comma.
function keyCaps(combo) {
  return str(combo, 60).split(" + ").filter(function(k) { return k !== "" })
}

// Whether a finding asks something of you. "Nothing to do…" answers are shown as a quiet tag instead.
function needsAction(item) {
  return !!item && item.action !== "" && !/^nothing to do/i.test(item.action)
}

// What's left of a "Nothing to do. …" answer once the tag says the first part.
function actionRest(item) {
  if (!item) return ""
  return item.action.replace(/^nothing to do[.;,]?\s*(just a heads-up\.?)?\s*/i, "")
}

// "3.0 GB to download" -> { value: "3.0 GB", label: "to download" }
function splitFact(text) {
  var m = /^([\d.,]+\s*[KMGT]?B)\s+(.*)$/.exec(str(text, 40))
  return m ? { value: m[1], label: m[2] } : { value: str(text, 40), label: "" }
}

// Group label for the topic list; worst first, so groups appear in this order.
function groupLabel(sev) {
  return sev === "high" ? "Do first" : (sev === "warn" ? "You'll notice" : (sev === "info" ? "Good to know" : "All fine"))
}

function parseItem(raw) {
  if (!raw || typeof raw !== "object") return null
  var action = str(raw.action, 300)
  var url = safeUrl(action)
  return {
    severity: oneOf(raw.severity, SEVERITIES, "info"),
    title: str(raw.title, 160),
    detail: str(raw.detail, 600),
    action: url ? "" : action,
    command: str(raw.command, 300),
    tech: str(raw.tech, 900),
    meta: str(raw.meta, 80),
    visual: parseVisual(raw.visual),
    url: url
  }
}

function parseSection(raw) {
  if (!raw || typeof raw !== "object") return null
  var items = []
  var src = Array.isArray(raw.items) ? raw.items.slice(0, MAX_ITEMS) : []
  for (var i = 0; i < src.length; i++) {
    var it = parseItem(src[i])
    if (it) items.push(it)
  }
  return {
    id: str(raw.id, 40),
    title: str(raw.title, 80),
    severity: oneOf(raw.severity, SEVERITIES, "info"),
    headline: str(raw.headline, 120),
    explain: str(raw.explain, 400),
    url: safeUrl(raw.url),
    items: items
  }
}

function parseReport(raw) {
  var r = typeof raw === "string" ? lastJson(raw) : raw
  if (!r || typeof r !== "object") return { ok: false, error: "No answer from the checker", sections: [] }
  if (r.ok !== true) return { ok: false, error: str(r.error || "The check failed", 300), sections: [] }
  var sections = []
  var src = Array.isArray(r.sections) ? r.sections.slice(0, MAX_SECTIONS) : []
  for (var i = 0; i < src.length; i++) {
    var s = parseSection(src[i])
    if (s) sections.push(s)
  }
  return {
    ok: true,
    error: "",
    current: str(r.current, 40),
    target: str(r.target, 40),
    risk: oneOf(r.risk, RISKS, "low"),
    blockers: Math.max(0, Math.floor(num(r.blockers))),
    warnings: Math.max(0, Math.floor(num(r.warnings))),
    generatedAt: num(r.generatedAt),
    summary: parseSummary(r.summary),
    sections: sections
  }
}

function parseSummary(raw) {
  var s = raw && typeof raw === "object" ? raw : {}
  var before = []
  var src = Array.isArray(s.before) ? s.before.slice(0, 8) : []
  for (var i = 0; i < src.length; i++) {
    if (!src[i] || typeof src[i] !== "object") continue
    before.push({ title: str(src[i].title, 160), action: str(src[i].action, 300), command: str(src[i].command, 300),
                  section: str(src[i].section, 80) })
  }
  var notice = []
  var nsrc = Array.isArray(s.notice) ? s.notice.slice(0, 10) : []
  for (var j = 0; j < nsrc.length; j++) {
    var n = nsrc[j]
    if (n && typeof n === "object") notice.push({ text: str(n.text, 160), visual: parseVisual(n.visual) })
    else notice.push({ text: str(n, 160), visual: null })
  }
  return {
    verdict: str(s.verdict, 200),
    before: before,
    notice: notice,
    noticeMore: Math.max(0, Math.floor(num(s.noticeMore))),
    restart: s.restart === true,
    download: str(s.download, 40),
    undo: s.undo === true
  }
}

function parseStatus(raw) {
  var s = typeof raw === "string" ? lastJson(raw) : raw
  if (!s || typeof s !== "object" || s.ok !== true) {
    return { ok: false, error: s ? str(s.error || "Could not check for updates", 300) : "", checkedAt: 0, current: "",
             target: "", pending: 0, plugins: [], report: null, verify: null, config: parseConfig(null), intro: parseIntro(null), updating: false }
  }
  var report = null
  if (s.report && typeof s.report === "object") {
    report = {
      target: str(s.report.target, 40),
      risk: oneOf(s.report.risk, RISKS, "low"),
      blockers: Math.max(0, Math.floor(num(s.report.blockers))),
      warnings: Math.max(0, Math.floor(num(s.report.warnings))),
      generatedAt: num(s.report.generatedAt)
    }
  }
  var verify = null
  if (s.verify && typeof s.verify === "object") {
    var vitems = []
    var vsrc = Array.isArray(s.verify.items) ? s.verify.items.slice(0, 20) : []
    for (var i = 0; i < vsrc.length; i++) {
      var it = parseItem(vsrc[i])
      if (it) vitems.push(it)
    }
    verify = { from: str(s.verify.from, 40), to: str(s.verify.to, 40), ok: s.verify.ok === true,
               canRestore: s.verify.canRestore === true, restoreNote: str(s.verify.restoreNote, 300), items: vitems }
  }
  var plugins = []
  var psrc = Array.isArray(s.plugins) ? s.plugins.slice(0, 30) : []
  for (var j = 0; j < psrc.length; j++) {
    if (psrc[j] && typeof psrc[j] === "object") plugins.push({ id: str(psrc[j].id, 80), commits: Math.max(0, Math.floor(num(psrc[j].commits))) })
  }
  return {
    ok: true,
    error: str(s.error, 300),
    checkedAt: num(s.checkedAt),
    current: str(s.current, 40),
    target: str(s.target, 40),
    pending: Math.max(0, Math.floor(num(s.pending))),
    plugins: plugins,
    report: report,
    verify: verify,
    config: parseConfig(s.config),
    intro: parseIntro(s.intro),
    updating: s.updating === true
  }
}

// The first-run "how to open Preflight" card: the lines to paste yourself (Preflight never edits those files).
// A missing field counts as seen, so an old backend never shows the card.
function parseIntro(raw) {
  var s = raw && typeof raw === "object" ? raw : {}
  return { seen: s.seen !== false,
           keybinding: str(s.keybinding, 200), bindingsPath: str(s.bindingsPath || "~/.config/hypr/bindings.lua", 200),
           menuLine: str(s.menuLine, 300), menuPath: str(s.menuPath || "~/.config/omarchy/extensions/omarchy-menu.jsonc", 200) }
}

function parseConfig(c) {
  var cfg = { checkHours: 6, autoAnalyze: true, githubLookups: true, hardwareLookups: false, showTechnical: false }
  if (!c || typeof c !== "object") return cfg
  if (typeof c.showTechnical === "boolean") cfg.showTechnical = c.showTechnical
  var h = Math.floor(num(c.checkHours))
  if (h >= 1 && h <= 48) cfg.checkHours = h
  if (typeof c.autoAnalyze === "boolean") cfg.autoAnalyze = c.autoAnalyze
  if (typeof c.githubLookups === "boolean") cfg.githubLookups = c.githubLookups
  if (typeof c.hardwareLookups === "boolean") cfg.hardwareLookups = c.hardwareLookups
  return cfg
}

// Which view the panel opens on: "after" (post-update check) when asked for or when there is one to show.
function initialView(payloadJson, status) {
  var p = {}
  try { p = JSON.parse(payloadJson || "{}") || {} } catch (e) { p = {} }
  if (p.view === "after" && status && status.verify) return "after"
  if (p.view === "report") return "report"
  return status && status.verify && !(status.target) ? "after" : "report"
}

// "1:4.6.0-1" -> "4.6.0", "4.6.0rc3-1" -> "4.6.0 RC3"
function shortVersion(v) {
  var s = str(v, 40).replace(/^\d+:/, "").replace(/-[^-]*$/, "")
  return s.replace(/(\d)(rc|beta|alpha)(\d*)$/i, function(_, d, tag, n) { return d + " " + tag.toUpperCase() + n })
}

function severityRank(sev) {
  var i = SEVERITIES.indexOf(sev)
  return i < 0 ? 2 : i
}

// The pill in the header. It says what to do, never just how scary things are.
function riskLabel(risk) {
  return risk === "high" ? "Do something first" : (risk === "medium" ? "Safe · changes ahead" : "Safe to update")
}

// What each icon means, shown on the overview so nobody has to guess.
var LEGEND = [
  { severity: "high", label: "Do first" },
  { severity: "warn", label: "You'll notice" },
  { severity: "info", label: "Good to know" },
  { severity: "ok", label: "Fine" }
]

function ago(unixSeconds, nowMs) {
  var t = num(unixSeconds)
  if (t <= 0) return ""
  var secs = Math.max(0, Math.floor((nowMs || Date.now()) / 1000 - t))
  if (secs < 60) return "just now"
  if (secs < 3600) return Math.floor(secs / 60) + " min ago"
  if (secs < 86400) return Math.floor(secs / 3600) + " h ago"
  return Math.floor(secs / 86400) + " d ago"
}

// Sections ordered worst first; "ok" sections last but kept (they reassure).
function orderedSections(sections) {
  var copy = (sections || []).slice()
  copy.sort(function(a, b) { return severityRank(a.severity) - severityRank(b.severity) })
  return copy
}

if (typeof module !== "undefined") {
  module.exports = { str: str, lastJson: lastJson, safeUrl: safeUrl, parseReport: parseReport, parseStatus: parseStatus,
                     shortVersion: shortVersion, ago: ago, parseConfig: parseConfig, initialView: initialView,
                     orderedSections: orderedSections, riskLabel: riskLabel, parseVisual: parseVisual, parseIntro: parseIntro, keyCaps: keyCaps,
                     needsAction: needsAction, actionRest: actionRest, splitFact: splitFact, groupLabel: groupLabel, parseSummary: parseSummary, LEGEND: LEGEND, severityRank: severityRank }
}
