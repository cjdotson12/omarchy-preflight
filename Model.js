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
  for (var j = 0; j < nsrc.length; j++) notice.push(str(nsrc[j], 160))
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
             target: "", pending: 0, plugins: [], report: null, verify: null, config: parseConfig(null) }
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
    config: parseConfig(s.config)
  }
}

function parseConfig(c) {
  var cfg = { checkHours: 6, autoAnalyze: true, githubLookups: true, showTechnical: false }
  if (!c || typeof c !== "object") return cfg
  if (typeof c.showTechnical === "boolean") cfg.showTechnical = c.showTechnical
  var h = Math.floor(num(c.checkHours))
  if (h >= 1 && h <= 48) cfg.checkHours = h
  if (typeof c.autoAnalyze === "boolean") cfg.autoAnalyze = c.autoAnalyze
  if (typeof c.githubLookups === "boolean") cfg.githubLookups = c.githubLookups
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
  { severity: "high", label: "Do this before you update" },
  { severity: "warn", label: "You'll notice this afterwards" },
  { severity: "info", label: "Good to know, nothing to do" },
  { severity: "ok", label: "Checked and fine" }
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
                     orderedSections: orderedSections, riskLabel: riskLabel, parseSummary: parseSummary, LEGEND: LEGEND, severityRank: severityRank }
}
