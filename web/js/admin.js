// The admin page: GET /api/admin/stats (aggregates only) as tables. Expected shape:
//   {users_saving, stats_opt_ins, without_title, titles: [{id, name, opt_ins, median_level, top_projects: [{slug, name, count}]}]}
// Other top-level numbers join the totals table, so a new aggregate shows up without touching this file.

import {api, onUnauthorized} from "./api.js";
import {$, esc, fmt} from "./util.js";

const isNum = v => typeof v === "number" && isFinite(v);
const label = k => String(k).replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
const cell = v => isNum(v) ? (Number.isInteger(v) ? fmt(v) : v.toFixed(2)) : v == null ? "—" : esc(v);

function table(head, rows, numeric = []) {
  const thead = head.some(Boolean) ? `<thead><tr>${head.map((h, i) => `<th${numeric.includes(i) ? ' class="n"' : ""}>${esc(h)}</th>`).join("")}</tr></thead>` : "";
  return `<table>${thead}`
    + `<tbody>${rows.map(r => `<tr>${r.map((v, i) => `<td${numeric.includes(i) ? ' class="n"' : ""}>${cell(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function titleSection(t) {
  const top = t.top_projects || [];
  return `<h2>${esc(t.name || t.id)}</h2>`
    + table(["", ""], [["Statistics opt-ins", t.opt_ins], ["Median level", t.median_level]], [1])
    + (top.length ? `<h3>Most planned projects</h3>` + table(["#", "Project", "Plans"], top.map((p, i) => [i + 1, p.name || p.slug, p.count]), [0, 2])
      : `<p class="meta">No planned projects yet.</p>`);
}

function render(stats) {
  const totals = Object.entries(stats).filter(([, v]) => !v || typeof v !== "object");
  const titles = Array.isArray(stats.titles) ? stats.titles : [];
  return (totals.length ? `<h2>Totals</h2>` + table(["", ""], totals.map(([k, v]) => [label(k), v]), [1]) : "")
    + titles.map(titleSection).join("");
}

async function boot() {
  onUnauthorized(() => location.replace("/"));
  const out = $("stats");
  try {
    out.innerHTML = render(await api.get("/api/admin/stats") || {}) || `<p class="meta">No statistics yet.</p>`;
  } catch (e) {
    if (e.status !== 401) out.innerHTML = `<p class="bad">${e.status === 404 ? "Not found." : esc(`Couldn't load the statistics: ${e.message}`)}</p>`;
  }
}

boot();
