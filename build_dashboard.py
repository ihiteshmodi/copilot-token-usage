#!/usr/bin/env python3
"""Build a static, interactive HTML dashboard of Copilot CLI token usage and AI credits.

Each run first copies usage rows from Copilot's session store (~/.copilot/session-store.db,
read-only) into a local archive database, then builds the HTML from that archive. Rows
the archive already has are updated in place, and rows Copilot later deletes stay in the
archive, so history survives any cleanup Copilot does.

The HTML is a single self-contained file written next to this script. Prompt text and
session summaries are deliberately NOT stored or included; only counts, token totals,
model names and workspace paths.

Usage:
    python3 build_dashboard.py [--db PATH] [--archive PATH] [--out PATH]
"""
import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path.home() / ".copilot" / "session-store.db"
DEFAULT_ARCHIVE = Path.home() / ".copilot-usage-archive" / "usage-archive.db"
DEFAULT_OUT = Path(__file__).resolve().parent / "copilot_token_usage_dashboard.html"

# Same table names as Copilot's store so USAGE_SQL works on either one.
ARCHIVE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    cwd TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS assistant_usage_events (
    event_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_read_tokens INTEGER,
    cache_write_tokens INTEGER,
    reasoning_tokens INTEGER,
    total_nano_aiu INTEGER,
    duration_ms INTEGER,
    initiator TEXT,
    created_at TEXT,
    first_archived_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_archive_usage_created ON assistant_usage_events(created_at);
"""

USAGE_COLUMNS = ("event_id", "session_id", "model", "input_tokens", "output_tokens",
                 "cache_read_tokens", "cache_write_tokens", "reasoning_tokens",
                 "total_nano_aiu", "duration_ms", "initiator", "created_at")

USAGE_UPSERT_SQL = (
    f"INSERT INTO assistant_usage_events ({', '.join(USAGE_COLUMNS)}) "
    f"SELECT {', '.join(USAGE_COLUMNS)} FROM src.assistant_usage_events WHERE event_id IS NOT NULL "
    f"ON CONFLICT(event_id) DO UPDATE SET "
    + ", ".join(f"{c} = excluded.{c}" for c in USAGE_COLUMNS if c != "event_id")
)

USAGE_SQL = """
SELECT u.session_id, u.model, u.input_tokens, u.output_tokens,
       u.cache_read_tokens, u.cache_write_tokens, u.reasoning_tokens,
       u.total_nano_aiu, u.duration_ms, u.initiator, u.created_at,
       COALESCE(s.cwd, '') AS cwd
FROM assistant_usage_events u
LEFT JOIN sessions s ON s.id = u.session_id
ORDER BY u.created_at
"""


def sync_archive(store_path, archive_path):
    """Copy new and changed rows from Copilot's store into the archive. Never deletes archive rows."""
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f"{archive_path.as_uri()}", uri=True)
    try:
        con.executescript(ARCHIVE_SCHEMA)
        before = con.execute("SELECT COUNT(*) FROM assistant_usage_events").fetchone()[0]
        con.execute("ATTACH DATABASE ? AS src", (f"{store_path.as_uri()}?mode=ro",))
        con.execute(
            "INSERT INTO sessions (id, cwd, created_at, updated_at) "
            "SELECT id, cwd, created_at, updated_at FROM src.sessions WHERE 1 "
            "ON CONFLICT(id) DO UPDATE SET cwd = excluded.cwd, updated_at = excluded.updated_at"
        )
        con.execute(USAGE_UPSERT_SQL)
        con.commit()
        after = con.execute("SELECT COUNT(*) FROM assistant_usage_events").fetchone()[0]
        con.execute("DETACH DATABASE src")
        return after - before, after
    finally:
        con.close()


def load_rows(archive_path):
    uri = f"{archive_path.as_uri()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(USAGE_SQL).fetchall()
    finally:
        con.close()


def build_payload(raw):
    """Compact payload: each request is one row; names are stored once and referenced by index."""
    def intern(table, values, key):
        if key not in table:
            table[key] = len(values)
            values.append(key)
        return table[key]

    workspaces, ws_index = [], {}
    models, model_index = [], {}
    initiators, init_index = [], {}
    sessions, session_index = [], {}
    rows = []

    for r in raw:
        ws = intern(ws_index, workspaces, r["cwd"] or "(no workspace)")
        sid = r["session_id"]
        if sid not in session_index:
            session_index[sid] = len(sessions)
            sessions.append([sid, ws])
        ts = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
        # Row layout: [ts_ms, sessionIdx, modelIdx, input, output, cacheRead, cacheWrite, reasoning, aiu, durationMs, initiatorIdx]
        rows.append([
            int(ts.timestamp() * 1000),
            session_index[sid],
            intern(model_index, models, r["model"] or "unknown"),
            r["input_tokens"] or 0,
            r["output_tokens"] or 0,
            r["cache_read_tokens"] or 0,
            r["cache_write_tokens"] or 0,
            r["reasoning_tokens"] or 0,
            r["total_nano_aiu"] or 0,
            r["duration_ms"] or 0,
            intern(init_index, initiators, r["initiator"] or "unknown"),
        ])

    return {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "sessions": sessions,
        "workspaces": workspaces,
        "models": models,
        "initiators": initiators,
        "rows": rows,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Copilot Token Usage Dashboard</title>
<style>
  :root { --bg:#0f1420; --card:#171f2e; --line:#26324a; --text:#e6ebf5; --muted:#8a96ad;
          --input:#5b8def; --output:#f0a64a; --cache:#4cc9a0; --accent:#9d7bf0; color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         background:var(--bg); color:var(--text); }
  header { padding:24px 32px 8px; }
  h1 { margin:0 0 4px; font-size:22px; }
  h2 { margin:0; font-size:15px; }
  h3 { font-size:13px; margin:16px 0 6px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .sub { color:var(--muted); font-size:13px; }
  .muted { color:var(--muted); }
  main { padding:16px 32px 40px; display:grid; gap:16px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; }
  .toolbar { position:sticky; top:0; z-index:10; margin:0 32px; border-radius:0 0 10px 10px; padding:12px 16px; }
  .row { display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; margin-bottom:10px; }
  .row:last-child { margin-bottom:0; }
  .row label { display:flex; flex-direction:column; gap:4px; font-size:12px; color:var(--muted); }
  input, select, button { font:inherit; background:var(--bg); color:var(--text); border:1px solid var(--line);
         border-radius:6px; padding:6px 10px; }
  input[type=search] { min-width:260px; }
  button { cursor:pointer; }
  button.on, .seg button.on { background:var(--accent); border-color:var(--accent); color:#fff; }
  .seg { display:inline-flex; }
  .seg button { border-radius:0; }
  .seg button:first-child { border-radius:6px 0 0 6px; }
  .seg button:last-child { border-radius:0 6px 6px 0; }
  .card-head { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:12px; }
  .card-head h2 { flex:1; }
  .kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; }
  .kpi .label, .hl .label { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }
  .kpi .value { font-size:26px; font-weight:600; margin-top:4px; }
  .hint { color:var(--muted); font-size:12px; margin-top:2px; }
  .hl-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; }
  .hl { background:#121a29; border:1px solid var(--line); border-radius:8px; padding:12px; }
  .hl-val { font-size:16px; font-weight:600; margin:4px 0; }
  .lk { background:none; border:none; color:var(--accent); padding:0; font-size:inherit; font-weight:600; }
  .two { display:grid; grid-template-columns:repeat(auto-fit,minmax(420px,1fr)); gap:16px; }
  .legend { display:flex; gap:16px; font-size:12px; color:var(--muted); margin-bottom:8px; }
  .dot { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:middle; }
  svg text { fill:var(--muted); font-size:10px; }
  rect.col { cursor:default; }
  rect.col[data-day] { cursor:pointer; }
  rect.col:hover { opacity:.8; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { text-align:right; padding:7px 8px; border-bottom:1px solid var(--line); white-space:nowrap; }
  th:first-child, td:first-child { text-align:left; }
  th { color:var(--muted); font-weight:500; }
  th.sortable { cursor:pointer; user-select:none; color:var(--text); }
  tr.click { cursor:pointer; }
  tr.click:hover td { background:#1d2639; }
  tr.sel td { background:#2a3756; }
  tr.detail td { background:#121a29; white-space:normal; padding:10px 16px 14px; }
  table.inner th, table.inner td { padding:5px 8px; }
  .bar { height:6px; background:var(--line); border-radius:3px; margin-top:4px; min-width:80px; }
  .bar > span { display:block; height:100%; background:var(--accent); border-radius:3px; }
  .credit { color:#f5d36b; }
  .tag { display:inline-block; padding:1px 6px; margin:1px 2px 1px 0; border-radius:4px;
         background:#24304a; color:#b9c6e0; font-size:11px; }
  .scroll { max-height:460px; overflow:auto; }
  details.card summary { cursor:pointer; font-weight:600; }
  .guide dt { font-weight:600; margin-top:8px; }
  .guide dd { margin:2px 0 0 0; color:var(--muted); }
  .guide ul { padding-left:18px; margin:6px 0; }
  .guide li { margin:4px 0; }
  footer { color:var(--muted); font-size:12px; padding:0 32px 32px; }
</style>
</head>
<body>
<header>
  <h1>Copilot Token Usage</h1>
  <div class="sub" id="subtitle"></div>
</header>

<section class="card toolbar">
  <div class="row">
    <div class="seg">
      <button data-preset="all" class="on">All time</button>
      <button data-preset="today">Today</button>
      <button data-preset="7d">Last 7 days</button>
      <button data-preset="30d">Last 30 days</button>
      <button data-preset="90d">Last 90 days</button>
      <button data-preset="month">This month</button>
    </div>
  </div>
  <div class="row">
    <label>From <input type="date" id="from"></label>
    <label>To <input type="date" id="to"></label>
    <label>Model <select id="model"></select></label>
    <label>Workspace <select id="ws"></select></label>
    <label>Initiator <select id="init"></select></label>
    <button id="reset">Reset filters</button>
  </div>
  <div class="sub" id="summary"></div>
</section>

<main>
  <section class="kpis" id="kpis"></section>

  <section class="card">
    <h2 style="margin-bottom:12px">Highlights</h2>
    <div class="hl-grid" id="highlights"></div>
  </section>

  <section class="card">
    <div class="card-head">
      <h2>Daily usage</h2>
      <div class="seg">
        <button data-metric="tokens" class="on">Tokens</button>
        <button data-metric="credits">Credits</button>
      </div>
      <span class="muted">Click a bar to focus on that day</span>
      <button id="exportDaily">Export CSV</button>
    </div>
    <div id="daily"></div>
  </section>

  <section class="card">
    <div class="card-head">
      <h2>Activity by hour of day (local time)</h2>
    </div>
    <div id="hourly"></div>
  </section>

  <div class="two">
    <section class="card">
      <h2 style="margin-bottom:12px">Models <span class="muted" style="font-weight:400">(click a row to filter)</span></h2>
      <div class="scroll"><table id="models"></table></div>
    </section>
    <section class="card">
      <h2 style="margin-bottom:12px">Workspaces <span class="muted" style="font-weight:400">(click a row to filter)</span></h2>
      <div class="scroll"><table id="workspaces"></table></div>
    </section>
  </div>

  <section class="card">
    <div class="card-head">
      <h2>Sessions <span class="muted" style="font-weight:400" id="sessionCount"></span></h2>
      <input type="search" id="search" placeholder="Search session id, workspace or model…">
      <button id="exportSessions">Export CSV</button>
    </div>
    <div class="muted" style="font-size:12px;margin-bottom:8px">Click a column header to sort. Click a session row to see its per-model breakdown.</div>
    <div class="scroll"><table id="sessions"></table></div>
  </section>

  <details class="card guide">
    <summary>How to read this dashboard</summary>
    <h3>Where to find things</h3>
    <ul>
      <li><b>Choose a date range:</b> use the preset buttons (Today, Last 7/30/90 days, This month), or pick From / To dates. Click a bar in Daily usage to focus on that day. Reset filters clears everything.</li>
      <li><b>Filter by model, workspace or initiator:</b> use the dropdowns, or click a row in the Models or Workspaces tables (click again to clear). The Highlights cards are clickable too.</li>
      <li><b>Credits per session:</b> the Sessions table. Click any session row to see how its credits split across models.</li>
      <li><b>Credits per model or workspace:</b> the Models and Workspaces tables, plus the Top model and Top workspace highlights.</li>
      <li><b>When you use Copilot most:</b> Daily usage (switch between Tokens and Credits) and Activity by hour of day.</li>
      <li><b>Find a specific session:</b> type in the search box above the Sessions table. Sort by any column header.</li>
      <li><b>Export:</b> the Export CSV buttons on the Daily and Sessions cards use the current filters.</li>
    </ul>
    <h3>Terms</h3>
    <dl>
      <dt>Requests</dt><dd>Model calls recorded in the usage store. One request is one model call.</dd>
      <dt>Input tokens</dt><dd>Prompt tokens sent to the model. This includes tokens served from cache.</dd>
      <dt>Cache read / Cache %</dt><dd>Input tokens served from the prompt cache. Cache % = cache read ÷ input tokens. Higher is cheaper and faster.</dd>
      <dt>Output tokens</dt><dd>Tokens the model generated.</dd>
      <dt>Reasoning tokens</dt><dd>Hidden thinking tokens, included in output for models that reason.</dd>
      <dt>AI credits</dt><dd>Usage cost as recorded per request (nano AI units ÷ 1e9). This is an estimate derived from the usage store.</dd>
      <dt>Est. $</dt><dd>Credits × $0.01. Estimate only; check your GitHub billing for the authoritative charge.</dd>
      <dt>Initiator</dt><dd>Whether a request came from you (user) or from Copilot working through its own steps (agent).</dd>
      <dt>Session</dt><dd>One Copilot CLI conversation. Shown as the first 8 characters of its id.</dd>
      <dt>Workspace</dt><dd>The folder Copilot was running in for that session.</dd>
    </dl>
  </details>
</main>
<footer>
  Source: local archive of Copilot's usage store (assistant_usage_events), synced by build_dashboard.py. Rows Copilot deletes later stay in the archive.
  Prompt text and session summaries are not included. Filtering and sorting run in your browser; nothing is sent anywhere.
  <br>Credits = total nano AI units ÷ 1e9 (same conversion as the Copilot Usage extension); est. $ = credits × $0.01.
</footer>

<script>
const D = __DATA__;
const MODELS = D.models, WS = D.workspaces, INITS = D.initiators, SESS = D.sessions, ROWS = D.rows;
// Row layout: [ts_ms, sessionIdx, modelIdx, input, output, cacheRead, cacheWrite, reasoning, aiu, durationMs, initiatorIdx]

const state = {from: "", to: "", model: "", ws: "", init: "", metric: "tokens", search: "", sortKey: "credits", sortDir: -1, open: null};
let lastDaily = [], lastSessions = [];

const $ = id => document.getElementById(id);
const pad2 = n => String(n).padStart(2, "0");
const ymd = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const dayOf = ms => ymd(new Date(ms));
const hourOf = ms => new Date(ms).getHours();
const todayStr = () => ymd(new Date());
const shiftDays = n => { const d = new Date(); d.setDate(d.getDate() + n); return ymd(d); };
const PRESETS = {
  all: () => ["", ""],
  today: () => [todayStr(), todayStr()],
  "7d": () => [shiftDays(-6), todayStr()],
  "30d": () => [shiftDays(-29), todayStr()],
  "90d": () => [shiftDays(-89), todayStr()],
  month: () => { const n = new Date(); return [ymd(new Date(n.getFullYear(), n.getMonth(), 1)), todayStr()]; },
};

const fmt = n => {
  n = Number(n) || 0;
  if (Math.abs(n) >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (Math.abs(n) >= 1e6) return (n / 1e6).toFixed(2) + "M";
  if (Math.abs(n) >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return String(n);
};
const pct = (a, b) => (b ? (100 * a / b).toFixed(1) + "%" : "–");
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const shortWs = p => p.split("/").filter(Boolean).slice(-2).join("/") || p;
const fcr = aiu => { const c = aiu / 1e9; return c.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: c >= 1 ? 2 : 4}); };
const usd = aiu => "$" + ((aiu / 1e9) * 0.01).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2});
const cfmt = v => { const c = v / 1e9; return c >= 1000 ? (c / 1000).toFixed(1) + "K" : c >= 100 ? String(Math.round(c)) : c.toFixed(1); };
const vfmt = v => state.metric === "tokens" ? fmt(v) : cfmt(v);
const metricVal = a => state.metric === "tokens" ? a.tok : a.aiu;
const dtMs = ms => new Date(ms).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
const dayLabel = d => new Date(d + "T00:00").toLocaleDateString(undefined, {weekday: "short", month: "short", day: "numeric", year: "numeric"});
const EMPTY = `<div class="muted">No usage in this selection. Try a wider date range or reset filters.</div>`;

function filtered() {
  const {from, to, model, ws, init} = state;
  return ROWS.filter(r => {
    const day = dayOf(r[0]);
    if (from && day < from) return false;
    if (to && day > to) return false;
    if (model && MODELS[r[2]] !== model) return false;
    if (ws && WS[SESS[r[1]][1]] !== ws) return false;
    if (init && INITS[r[10]] !== init) return false;
    return true;
  });
}

function agg(rows) {
  const a = {req: 0, inp: 0, out: 0, cr: 0, cw: 0, reas: 0, aiu: 0, dur: 0};
  for (const r of rows) {
    a.req++; a.inp += r[3]; a.out += r[4]; a.cr += r[5]; a.cw += r[6];
    a.reas += r[7]; a.aiu += r[8]; a.dur += r[9];
  }
  a.tok = a.inp + a.out;
  return a;
}

function groupBy(rows, keyFn) {
  const m = new Map();
  for (const r of rows) {
    const k = keyFn(r);
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(r);
  }
  return m;
}

function best(groups, score) {
  let b = null;
  for (const [k, rs] of groups) {
    const a = agg(rs), s = score(a);
    if (!b || s > b.s) b = {k, a, s};
  }
  return b;
}

function breakdown(rs) {
  const groups = [...groupBy(rs, r => r[2]).entries()]
    .map(([m, g]) => ({name: MODELS[m], a: agg(g)}))
    .sort((x, y) => y.a.aiu - x.a.aiu);
  return `<table class="inner"><thead><tr><th>Model in this session</th><th>Requests</th><th>Credits</th><th>Est. $</th><th>Input</th><th>Output</th><th>Cache %</th></tr></thead><tbody>`
    + groups.map(g => `<tr><td>${esc(g.name)}</td><td>${fmt(g.a.req)}</td><td class="credit">${fcr(g.a.aiu)}</td><td>${usd(g.a.aiu)}</td>`
      + `<td>${fmt(g.a.inp)}</td><td>${fmt(g.a.out)}</td><td>${pct(g.a.cr, g.a.inp)}</td></tr>`).join("")
    + "</tbody></table>";
}

function renderToolbar(rows) {
  const active = Object.keys(PRESETS).find(k => {
    const [f, t] = PRESETS[k]();
    return f === state.from && t === state.to;
  }) || "";
  document.querySelectorAll("[data-preset]").forEach(b => b.classList.toggle("on", b.dataset.preset === active));
  document.querySelectorAll("[data-metric]").forEach(b => b.classList.toggle("on", b.dataset.metric === state.metric));
  $("from").value = state.from;
  $("to").value = state.to;
  $("model").value = state.model;
  $("ws").value = state.ws;
  $("init").value = state.init;

  const parts = [state.from || state.to ? `${state.from || "…"} → ${state.to || "…"}` : "All dates"];
  if (state.model) parts.push("model: " + state.model);
  if (state.ws) parts.push("workspace: " + shortWs(state.ws));
  if (state.init) parts.push("initiator: " + state.init);
  const sessions = new Set(rows.map(r => r[1])).size;
  $("summary").textContent = `Showing ${fmt(rows.length)} of ${fmt(ROWS.length)} requests across ${sessions} sessions · ${parts.join(" · ")}`;
}

function kpi(label, value, hint) {
  return `<div class="card kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
}

function renderKpis(rows) {
  const a = agg(rows);
  const sessions = new Set(rows.map(r => r[1])).size;
  $("kpis").innerHTML = [
    kpi("Total tokens", fmt(a.tok), `${fmt(a.inp)} in · ${fmt(a.out)} out`),
    kpi("Requests", fmt(a.req), `${sessions} sessions`),
    kpi("AI credits", fcr(a.aiu), a.req ? `${fcr(a.aiu / a.req)} per request` : "–"),
    kpi("Est. cost", usd(a.aiu), "credits × $0.01 (estimate)"),
    kpi("Cache hit rate", pct(a.cr, a.inp), `${fmt(a.cr)} tokens read from cache`),
    kpi("Reasoning tokens", fmt(a.reas), `${pct(a.reas, a.out)} of output`),
    kpi("Avg input / request", fmt(Math.round(a.inp / Math.max(a.req, 1))), "prompt size per call"),
  ].join("");
}

function renderHighlights(rows) {
  const el = $("highlights");
  if (!rows.length) { el.innerHTML = EMPTY; return; }
  const bDay = best(groupBy(rows, r => dayOf(r[0])), a => a.aiu);
  const bModel = best(groupBy(rows, r => r[2]), a => a.aiu);
  const bWs = best(groupBy(rows, r => SESS[r[1]][1]), a => a.aiu);
  const bSess = best(groupBy(rows, r => r[1]), a => a.aiu);
  const bHour = best(groupBy(rows, r => hourOf(r[0])), a => a.tok);
  const card = (label, body, hint) => `<div class="hl"><div class="label">${label}</div><div class="hl-val">${body}</div><div class="hint">${hint}</div></div>`;
  el.innerHTML = [
    card("Busiest day", `<button class="lk" data-day="${bDay.k}">${dayLabel(bDay.k)}</button>`,
      `${fcr(bDay.a.aiu)} credits · ${fmt(bDay.a.tok)} tokens · click to focus`),
    card("Top model", `<button class="lk" data-model="${esc(MODELS[bModel.k])}">${esc(MODELS[bModel.k])}</button>`,
      `${fcr(bModel.a.aiu)} credits · ${fmt(bModel.a.req)} requests · click to filter`),
    card("Top workspace", `<button class="lk" data-ws="${esc(WS[bWs.k])}" title="${esc(WS[bWs.k])}">${esc(shortWs(WS[bWs.k]))}</button>`,
      `${fcr(bWs.a.aiu)} credits · click to filter`),
    card("Costliest session", `<code>${esc(SESS[bSess.k][0].slice(0, 8))}</code> <span class="muted">${esc(shortWs(WS[SESS[bSess.k][1]]))}</span>`,
      `${fcr(bSess.a.aiu)} credits · ${usd(bSess.a.aiu)} est.`),
    card("Peak hour", `${pad2(bHour.k)}:00–${pad2((bHour.k + 1) % 24)}:00`,
      `${fmt(bHour.a.tok)} tokens in this hour of the day`),
  ].join("");
}

// items: [{a, tick, title, attr}] ; draws stacked columns (tokens) or single columns (credits)
function drawColumns(el, items, labelEvery) {
  if (!items.length) { el.innerHTML = EMPTY; return; }
  const W = 1000, H = 260, pad = {l: 56, r: 12, t: 10, b: 30};
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const max = Math.max(...items.map(it => metricVal(it.a)), 1);
  const y = v => pad.t + ih - (v / max) * ih;
  const bw = iw / items.length;
  const tokens = state.metric === "tokens";
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%">`;
  for (let i = 0; i <= 4; i++) {
    const v = max * i / 4, yy = y(v);
    svg += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${yy}" y2="${yy}" stroke="#26324a"/>`;
    svg += `<text x="${pad.l - 6}" y="${yy + 3}" text-anchor="end">${vfmt(v)}</text>`;
  }
  items.forEach((it, i) => {
    const x = pad.l + i * bw + bw * 0.12, w = bw * 0.76;
    const segs = tokens
      ? [[it.a.inp - it.a.cr, "#5b8def", "Input (uncached)"], [it.a.cr, "#4cc9a0", "Cache read"], [it.a.out, "#f0a64a", "Output"]]
      : [[it.a.aiu, "#f5d36b", "Credits"]];
    let base = 0;
    for (const [v, color] of segs) {
      if (v <= 0) continue;
      const top = y(base + v), bottom = y(base);
      svg += `<rect class="col" ${it.attr} x="${x}" y="${top}" width="${w}" height="${bottom - top}" fill="${color}"><title>${esc(it.title)}</title></rect>`;
      base += v;
    }
    if (i % labelEvery === 0) svg += `<text x="${x + w / 2}" y="${H - 10}" text-anchor="middle">${it.tick}</text>`;
  });
  svg += "</svg>";
  const legend = tokens
    ? `<div class="legend"><span><span class="dot" style="background:#5b8def"></span>Input (uncached)</span><span><span class="dot" style="background:#4cc9a0"></span>Cache read</span><span><span class="dot" style="background:#f0a64a"></span>Output</span></div>`
    : `<div class="legend"><span><span class="dot" style="background:#f5d36b"></span>AI credits</span></div>`;
  el.innerHTML = legend + svg;
}

function renderDaily(rows) {
  if (!rows.length) { $("daily").innerHTML = EMPTY; lastDaily = []; return; }
  const groups = groupBy(rows, r => dayOf(r[0]));
  const keys = [...groups.keys()].sort();
  const days = [];
  for (let c = new Date(keys[0] + "T00:00"), end = new Date(keys[keys.length - 1] + "T00:00"); c <= end; c.setDate(c.getDate() + 1)) {
    days.push(ymd(c));
  }
  lastDaily = days.map(d => ({d, a: agg(groups.get(d) || [])}));
  const items = lastDaily.map(({d, a}) => ({
    a, tick: d.slice(5), attr: `data-day="${d}"`,
    title: `${dayLabel(d)} — ${fmt(a.tok)} tokens · ${fcr(a.aiu)} credits (${usd(a.aiu)}) · click to focus`,
  }));
  drawColumns($("daily"), items, Math.ceil(items.length / 15));
}

function renderHourly(rows) {
  const groups = groupBy(rows, r => hourOf(r[0]));
  const items = [];
  for (let h = 0; h < 24; h++) {
    const a = agg(groups.get(h) || []);
    items.push({a, tick: pad2(h), attr: "", title: `${pad2(h)}:00–${pad2((h + 1) % 24)}:00 — ${fmt(a.tok)} tokens · ${fcr(a.aiu)} credits`});
  }
  drawColumns($("hourly"), rows.length ? items : [], 3);
  if (!rows.length) $("hourly").innerHTML = EMPTY;
}

function renderBuckets(rows, kind) {
  const isModel = kind === "model";
  const el = $(isModel ? "models" : "workspaces");
  const names = isModel ? MODELS : WS;
  const keyFn = isModel ? (r => r[2]) : (r => SESS[r[1]][1]);
  const sel = isModel ? state.model : state.ws;
  const groups = [...groupBy(rows, keyFn).entries()]
    .map(([k, rs]) => ({name: names[k], a: agg(rs), sessions: new Set(rs.map(r => r[1])).size}))
    .sort((x, y) => y.a.aiu - x.a.aiu);
  const total = agg(rows).aiu || 1;
  el.innerHTML = `<thead><tr><th>${isModel ? "Model" : "Workspace"}</th><th>Sessions</th><th>Requests</th><th>Credits</th><th>Est. $</th>`
    + `<th>Input</th><th>Output</th><th>Cache %</th><th>Share of credits</th></tr></thead><tbody>`
    + (groups.length ? groups.map(g => {
      const label = isModel ? g.name : shortWs(g.name);
      return `<tr class="click${g.name === sel ? " sel" : ""}" data-${isModel ? "model" : "ws"}="${esc(g.name)}" title="${esc(g.name)}">`
        + `<td>${esc(label)}</td><td>${fmt(g.sessions)}</td><td>${fmt(g.a.req)}</td>`
        + `<td class="credit">${fcr(g.a.aiu)}</td><td>${usd(g.a.aiu)}</td><td>${fmt(g.a.inp)}</td><td>${fmt(g.a.out)}</td>`
        + `<td>${pct(g.a.cr, g.a.inp)}</td>`
        + `<td style="min-width:120px">${pct(g.a.aiu, total)}<div class="bar"><span style="width:${100 * g.a.aiu / total}%"></span></div></td></tr>`;
    }).join("") : `<tr><td colspan="9" class="muted">No usage in this selection.</td></tr>`)
    + "</tbody>";
}

function renderSessions(rows) {
  const q = state.search.trim().toLowerCase();
  const list = [...groupBy(rows, r => r[1]).entries()].map(([s, rs]) => ({
    s,
    id: SESS[s][0],
    ws: WS[SESS[s][1]],
    models: [...new Set(rs.map(r => MODELS[r[2]]))].sort(),
    rs,
    a: agg(rs),
    first: rs.reduce((m, r) => Math.min(m, r[0]), Infinity),
    last: rs.reduce((m, r) => Math.max(m, r[0]), -Infinity),
  })).filter(x => !q || (x.id + " " + x.ws + " " + x.models.join(" ")).toLowerCase().includes(q));

  const keyOf = {
    session: x => x.id, workspace: x => x.ws, requests: x => x.a.req, credits: x => x.a.aiu,
    input: x => x.a.inp, output: x => x.a.out, cache: x => (x.a.inp ? x.a.cr / x.a.inp : 0),
    first: x => x.first, last: x => x.last,
  };
  const key = keyOf[state.sortKey];
  list.sort((x, y) => {
    const p = key(x), q2 = key(y);
    return (p > q2 ? 1 : p < q2 ? -1 : 0) * state.sortDir;
  });
  lastSessions = list;
  $("sessionCount").textContent = `(${list.length} session${list.length === 1 ? "" : "s"})`;

  const cols = [["session", "Session"], ["workspace", "Workspace"], [null, "Models"], ["requests", "Requests"],
                ["credits", "Credits"], ["credits", "Est. $"], ["input", "Input"], ["output", "Output"],
                ["cache", "Cache %"], ["first", "First used"], ["last", "Last used"]];
  const head = "<thead><tr>" + cols.map(([k, label]) => {
    if (!k) return `<th>${label}</th>`;
    const arrow = state.sortKey === k ? (state.sortDir > 0 ? " ▲" : " ▼") : "";
    return `<th class="sortable" data-sort="${k}">${label}${arrow}</th>`;
  }).join("") + "</tr></thead>";

  const body = list.map(x => {
    const open = state.open === String(x.s);
    let html = `<tr class="click${open ? " sel" : ""}" data-sess="${x.s}">`
      + `<td title="${esc(x.id)}"><code>${esc(x.id.slice(0, 8))}</code></td>`
      + `<td class="wrap" title="${esc(x.ws)}">${esc(shortWs(x.ws))}</td>`
      + `<td class="wrap">${x.models.map(m => `<span class="tag">${esc(m)}</span>`).join("")}</td>`
      + `<td>${fmt(x.a.req)}</td><td class="credit">${fcr(x.a.aiu)}</td><td>${usd(x.a.aiu)}</td>`
      + `<td>${fmt(x.a.inp)}</td><td>${fmt(x.a.out)}</td><td>${pct(x.a.cr, x.a.inp)}</td>`
      + `<td>${dtMs(x.first)}</td><td>${dtMs(x.last)}</td></tr>`;
    if (open) html += `<tr class="detail"><td colspan="11">${breakdown(x.rs)}</td></tr>`;
    return html;
  }).join("");

  $("sessions").innerHTML = head + "<tbody>"
    + (body || `<tr><td colspan="11" class="muted">No sessions match.</td></tr>`) + "</tbody>";
}

function render() {
  const rows = filtered();
  renderToolbar(rows);
  renderKpis(rows);
  renderHighlights(rows);
  renderDaily(rows);
  renderHourly(rows);
  renderBuckets(rows, "model");
  renderBuckets(rows, "ws");
  renderSessions(rows);
}

function setRange(f, t) {
  if (f && t && f > t) [f, t] = [t, f];
  state.from = f;
  state.to = t;
  render();
}

function download(name, table) {
  const csv = table.map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([csv], {type: "text/csv"}));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function init() {
  $("model").innerHTML = '<option value="">All models</option>' + MODELS.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
  $("ws").innerHTML = '<option value="">All workspaces</option>' + WS.map(w => `<option value="${esc(w)}">${esc(shortWs(w))}</option>`).join("");
  $("init").innerHTML = '<option value="">All initiators</option>' + INITS.map(i => `<option value="${esc(i)}">${esc(i)}</option>`).join("");

  const first = ROWS.length ? dtMs(ROWS[0][0]) : "–";
  const last = ROWS.length ? dtMs(ROWS[ROWS.length - 1][0]) : "–";
  $("subtitle").textContent = `${SESS.length} sessions · ${fmt(ROWS.length)} model requests · ${first} → ${last} · generated ${dtMs(Date.parse(D.generated))}`;

  document.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => { const [f, t] = PRESETS[b.dataset.preset](); setRange(f, t); });
  document.querySelectorAll("[data-metric]").forEach(b => b.onclick = () => { state.metric = b.dataset.metric; render(); });
  $("from").onchange = () => setRange($("from").value, state.to);
  $("to").onchange = () => setRange(state.from, $("to").value);
  $("model").onchange = () => { state.model = $("model").value; render(); };
  $("ws").onchange = () => { state.ws = $("ws").value; render(); };
  $("init").onchange = () => { state.init = $("init").value; render(); };
  $("reset").onclick = () => {
    Object.assign(state, {from: "", to: "", model: "", ws: "", init: "", search: ""});
    $("search").value = "";
    render();
  };
  $("search").oninput = e => { state.search = e.target.value; render(); };
  $("exportDaily").onclick = () => download("copilot-usage-daily.csv", [
    ["date", "requests", "input_tokens", "output_tokens", "cache_read_tokens", "credits", "est_usd"],
    ...lastDaily.map(({d, a}) => [d, a.req, a.inp, a.out, a.cr, (a.aiu / 1e9).toFixed(4), ((a.aiu / 1e9) * 0.01).toFixed(4)]),
  ]);
  $("exportSessions").onclick = () => download("copilot-usage-sessions.csv", [
    ["session_id", "workspace", "models", "requests", "input_tokens", "output_tokens", "cache_read_tokens", "credits", "est_usd", "first_used", "last_used"],
    ...lastSessions.map(x => [x.id, x.ws, x.models.join(" | "), x.a.req, x.a.inp, x.a.out, x.a.cr,
      (x.a.aiu / 1e9).toFixed(4), ((x.a.aiu / 1e9) * 0.01).toFixed(4),
      new Date(x.first).toISOString(), new Date(x.last).toISOString()]),
  ]);

  document.addEventListener("click", e => {
    const t = e.target.closest("[data-day],[data-model],[data-ws],[data-sess],[data-sort]");
    if (!t) return;
    if (t.dataset.day) setRange(t.dataset.day, t.dataset.day);
    else if (t.dataset.model !== undefined) { state.model = state.model === t.dataset.model ? "" : t.dataset.model; render(); }
    else if (t.dataset.ws !== undefined) { state.ws = state.ws === t.dataset.ws ? "" : t.dataset.ws; render(); }
    else if (t.dataset.sess !== undefined) { state.open = state.open === t.dataset.sess ? null : t.dataset.sess; render(); }
    else if (t.dataset.sort) {
      if (state.sortKey === t.dataset.sort) state.sortDir *= -1;
      else { state.sortKey = t.dataset.sort; state.sortDir = -1; }
      render();
    }
  });

  render();
}

init();
</script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Copilot store to sync from (read-only)")
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE, help="local archive database")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.db = args.db.expanduser().resolve()
    args.archive = args.archive.expanduser().resolve()
    args.out = args.out.expanduser()

    if args.db.exists():
        added, total = sync_archive(args.db, args.archive)
        print(f"Synced from {args.db}: {added} new requests, {total} in archive")
    elif args.archive.exists():
        print(f"Warning: store not found at {args.db}; building from existing archive only")
    else:
        raise SystemExit(f"No Copilot store at {args.db} and no archive at {args.archive}")

    raw = load_rows(args.archive)
    payload = build_payload(raw)
    data_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    args.out.write_text(HTML_TEMPLATE.replace("__DATA__", data_json), encoding="utf-8")

    total_credits = sum(r[8] for r in payload["rows"]) / 1e9
    print(f"Wrote {args.out}")
    print(f"  {len(payload['rows'])} requests, {len(payload['sessions'])} sessions, "
          f"{len(payload['models'])} models, {len(payload['workspaces'])} workspaces")
    print(f"  total AI credits: {total_credits:,.2f} (est. ${total_credits * 0.01:,.2f})")


if __name__ == "__main__":
    main()
