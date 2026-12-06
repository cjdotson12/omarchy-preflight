#!/usr/bin/env node
// UI helper tests: node tests/model_test.js
const fs = require("fs")
const path = require("path")

const src = fs.readFileSync(path.join(__dirname, "..", "Model.js"), "utf8").replace(/^\.pragma library\s*$/m, "")
const module_ = { exports: {} }
new Function("module", src)(module_)
const M = module_.exports

let fails = 0
function check(name, cond, extra) {
  console.log((cond ? "PASS " : "FAIL ") + name + (cond ? "" : "  " + JSON.stringify(extra)))
  if (!cond) fails++
}

// ---- URLs: only Omarchy's own GitHub and news pages open ------------------------------
check("issue link allowed", M.safeUrl("https://github.com/omacom/omarchy/issues/123") !== "")
check("news link allowed", M.safeUrl("https://omarchy.org/news/2026/12/omarchy-4-6/") !== "")
check("other GitHub repos refused", M.safeUrl("https://github.com/evil/omarchy/issues/1") === "")
check("lookalike host refused", M.safeUrl("https://github.com.evil.test/omacom/omarchy/issues/1") === "")
check("file URLs refused", M.safeUrl("file:///etc/passwd") === "")
check("javascript URLs refused", M.safeUrl("javascript:alert(1)") === "")
check("query strings refused", M.safeUrl("https://github.com/omacom/omarchy/issues/1?x=<img>") === "")

// ---- report parsing ------------------------------------------------------------------
const raw = JSON.stringify({
  ok: true, current: "4.5.0-3", target: "4.6.0-1", risk: "high", blockers: 2, warnings: "7", generatedAt: 1796500000,
  sections: [
    { id: "notes", title: "Release highlights", severity: "info", headline: "18", url: "https://omarchy.org/news/2026/12/omarchy-4-6/", items: [] },
    { id: "plugins", title: "Your plugins", severity: "high", headline: "1 will break",
      items: [{ severity: "high", title: "<img src=x>", detail: "a\nb", action: "Update it" },
              { severity: "bogus", title: "#1 issue", action: "https://github.com/omacom/omarchy/issues/1" }] },
    { id: "rollback", title: "Rollback", severity: "ok", headline: "ok", items: [] },
  ],
})
const r = M.parseReport("some noise\n" + raw)
check("report parses from the last JSON line", r.ok && r.target === "4.6.0-1", r)
check("numbers are coerced", r.warnings === 7)
check("unknown severities fall back to info", r.sections[1].items[1].severity === "info")
check("an action that is a safe URL becomes a link", r.sections[1].items[1].url !== "" && r.sections[1].items[1].action === "")
check("plain actions stay text", r.sections[1].items[0].action === "Update it")
check("markup is kept as plain text, never interpreted", r.sections[1].items[0].title === "<img src=x>")
check("control characters are removed", r.sections[1].items[0].detail === "a b")
check("worst sections sort first", M.orderedSections(r.sections)[0].id === "plugins")
check("ok sections sort last", M.orderedSections(r.sections)[2].id === "rollback")
check("failed report keeps the error", M.parseReport('{"ok": false, "error": "boom"}').error === "boom")
check("garbage is a clean failure", M.parseReport("not json").ok === false)
check("huge item lists are capped", M.parseReport({ ok: true, sections: [{ items: new Array(500).fill({ title: "x" }) }] }).sections[0].items.length <= 61)

// ---- status, config, views -----------------------------------------------------------
const pending = M.parseStatus(JSON.stringify({ ok: true, current: "4.5.0-3", target: "4.6.0-1", pending: 333, plugins: [] }))
check("status parses", pending.ok && pending.pending === 333)
check("missing config gets defaults", pending.config.checkHours === 6 && pending.config.autoAnalyze === true)
check("config is bounded", M.parseStatus({ ok: true, config: { checkHours: 999, githubLookups: false } }).config.checkHours === 6)
check("config booleans are read", M.parseStatus({ ok: true, config: { githubLookups: false } }).config.githubLookups === false)
check("a broken status still has the full shape", (function(s) { return !s.ok && Array.isArray(s.plugins) && s.config.checkHours === 6 })(M.parseStatus("oops")))
const after = M.parseStatus({ ok: true, target: "", plugins: [], verify: { from: "4.5.0-3", to: "4.6.0-1", ok: false, canRestore: true, items: [] } })
check("restore offer is read", after.verify.canRestore === true)
check("the notification's view opens the after view", M.initialView('{"view":"after"}', after) === "after")
check("with no pending update the last check shows first", M.initialView("{}", after) === "after")
check("with a pending update the report shows first", M.initialView("{}", M.parseStatus({ ok: true, target: "4.7.0-1", plugins: [], verify: after.verify })) === "report")
check("asking for after with nothing to show falls back", M.initialView('{"view":"after"}', pending) === "report")
check("bad payload is ignored", M.initialView("{not json", pending) === "report")

// ---- the menu entry, read by Omarchy's own menu parser -----------------------------------
const menuModel = "/usr/share/omarchy/shell/plugins/menu/MenuModel.js"
const menuFile = process.env.PREFLIGHT_MENU_FILE
if (menuFile && fs.existsSync(menuModel)) {
  const msrc = fs.readFileSync(menuModel, "utf8").replace(/^\.pragma.*$/m, "").replace(/^\.import.*$/mg, "")
  const mm = { exports: {} }
  new Function("module", msrc + "\nmodule.exports = { readMenuJsonc: readMenuJsonc }")(mm)
  const rows = mm.exports.readMenuJsonc(fs.readFileSync(menuFile, "utf8"))
  check("Omarchy's menu reader accepts the file with our entry", rows !== null, rows)
  check("our row is there", !!rows && rows.some(r => r.id === "update.preflight" && r.parent === "update"), rows)
  check("the user's own rows are kept", !!rows && rows.some(r => r.id === "personal"), rows)
} else {
  console.log("SKIP menu parser check (run via tests/run.sh on an Omarchy machine)")
}

// ---- overview and plain-language fields --------------------------------------------------
const full = M.parseReport({ ok: true, risk: "medium", summary: { verdict: "Safe to update.", before: [{ title: "x", action: "do y", command: "omarchy pkg add z" }],
  notice: ["a", "b"], noticeMore: 3, restart: true, download: "3.0 GB to download", undo: true },
  sections: [{ id: "changes", title: "T", explain: "What this checks", items: [{ severity: "warn", title: "t", action: "Nothing to do.", command: "omarchy pkg add evince", tech: "raw" }] }] })
check("summary parses", full.summary.verdict === "Safe to update." && full.summary.before[0].command === "omarchy pkg add z")
check("summary facts parse", full.summary.restart && full.summary.undo && full.summary.download === "3.0 GB to download")
check("section explanation parses", full.sections[0].explain === "What this checks")
check("commands and technical details parse", full.sections[0].items[0].command === "omarchy pkg add evince" && full.sections[0].items[0].tech === "raw")
check("a missing summary is empty, not broken", M.parseReport({ ok: true, sections: [] }).summary.before.length === 0)
check("the risk label says what to do", M.riskLabel("high") === "Do something first" && M.riskLabel("low") === "Safe to update")
check("every icon has a meaning", M.LEGEND.length === 4)
check("technical details are off by default", M.parseStatus({ ok: true }).config.showTechnical === false)
check("technical details setting is read", M.parseStatus({ ok: true, config: { showTechnical: true } }).config.showTechnical === true)

// ---- text ----------------------------------------------------------------------------
check("short version", M.shortVersion("1:4.6.0-1") === "4.6.0", M.shortVersion("1:4.6.0-1"))
check("rc version", M.shortVersion("4.6.0rc3-1") === "4.6.0 RC3", M.shortVersion("4.6.0rc3-1"))
check("ago in minutes", M.ago(1000, 1000 * 1000 + 300 * 1000) === "5 min ago")
check("ago of nothing is empty", M.ago(0) === "")

console.log("")
console.log(fails === 0 ? "all passed" : fails + " failed")
process.exit(fails ? 1 : 0)
