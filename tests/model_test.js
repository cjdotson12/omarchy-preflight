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

// ---- status and bar state ------------------------------------------------------------
const pending = M.parseStatus(JSON.stringify({ ok: true, current: "4.5.0-3", target: "4.6.0-1", pending: 333, plugins: [] }))
check("pending update shows the icon", M.barState(pending, false).visible && M.barState(pending, false).tone === "pending")
check("checking shows busy", M.barState(pending, true).tone === "busy")
const risky = M.parseStatus({ ok: true, target: "4.6.0-1", plugins: [], report: { target: "4.6.0-1", risk: "high" } })
check("high risk shows red", M.barState(risky, false).tone === "high")
const current = M.parseStatus({ ok: true, target: "", plugins: [] })
check("up to date hides the icon", !M.barState(current, false).visible)
const plugins = M.parseStatus({ ok: true, target: "", plugins: [{ id: "x", commits: 3 }] })
check("plugin updates alone show the icon", M.barState(plugins, false).visible)
const verified = M.parseStatus({ ok: true, target: "", plugins: [], verify: { from: "4.5.0-3", to: "4.6.0-1", ok: false, items: [] } })
check("a failed post-update check shows red", M.barState(verified, false).tone === "high")
check("broken status hides the icon", !M.barState(M.parseStatus("oops"), false).visible)

// ---- text ----------------------------------------------------------------------------
check("short version", M.shortVersion("1:4.6.0-1") === "4.6.0", M.shortVersion("1:4.6.0-1"))
check("rc version", M.shortVersion("4.6.0rc3-1") === "4.6.0 RC3", M.shortVersion("4.6.0rc3-1"))
check("tooltip names the release", M.tooltip(pending, false).indexOf("4.6.0") >= 0)
check("tooltip says up to date", M.tooltip(current, false) === "Omarchy is up to date")
check("ago in minutes", M.ago(1000, 1000 * 1000 + 300 * 1000) === "5 min ago")
check("ago of nothing is empty", M.ago(0) === "")

console.log("")
console.log(fails === 0 ? "all passed" : fails + " failed")
process.exit(fails ? 1 : 0)
