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
  var action = str(raw.action, 200)
  var url = safeUrl(action)
  return {
    severity: oneOf(raw.severity, SEVERITIES, "info"),
    title: str(raw.title, 160),
    detail: str(raw.detail),
    action: url ? "" : action,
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
    sections: sections
  }
}

function parseStatus(raw) {
  var s = typeof raw === "string" ? lastJson(raw) : raw
  if (!s || typeof s !== "object" || s.ok !== true) {
    return { ok: false, error: str(s && s.error ? s.error : "Could not check for updates", 300) }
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
    verify = { from: str(s.verify.from, 40), to: str(s.verify.to, 40), ok: s.verify.ok === true, items: vitems }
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
    verify: verify
  }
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

function riskLabel(risk) {
  return risk === "high" ? "Will break things" : (risk === "medium" ? "Worth a look first" : "Looks safe")
}

// What the bar icon should say, given status and whether a check is running.
function barState(status, analyzing) {
  if (!status || !status.ok) return { visible: false, tone: "none" }
  if (status.verify && !status.verify.ok) return { visible: true, tone: "high" }
  if (status.verify) return { visible: true, tone: "ok" }
  if (status.target === "" && status.plugins.length === 0) return { visible: false, tone: "none" }
  if (analyzing) return { visible: true, tone: "busy" }
  if (status.target !== "" && status.report) {
    return { visible: true, tone: status.report.risk === "high" ? "high" : (status.report.risk === "medium" ? "warn" : "ok") }
  }
  return { visible: true, tone: "pending" }
}

function tooltip(status, analyzing) {
  if (!status || !status.ok) return "Preflight"
  if (status.verify) return status.verify.ok ? "Updated to Omarchy " + shortVersion(status.verify.to) + ": all good"
                                           : "Updated to Omarchy " + shortVersion(status.verify.to) + ": something needs a look"
  if (status.target === "") {
    if (status.plugins.length > 0) return status.plugins.length === 1 ? "1 plugin update" : status.plugins.length + " plugin updates"
    return "Omarchy is up to date"
  }
  var head = "Omarchy " + shortVersion(status.target) + " is available"
  if (analyzing) return head + ": checking what it changes…"
  if (!status.report) return head
  return head + ": " + riskLabel(status.report.risk).toLowerCase()
}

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
                     shortVersion: shortVersion, barState: barState, tooltip: tooltip, ago: ago,
                     orderedSections: orderedSections, riskLabel: riskLabel, severityRank: severityRank }
}
