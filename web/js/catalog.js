// "Add a project": the card grid of every outer-core project, one tab per rule of the chosen title plus
// "Counts for nothing", a search box, and the add button. A project validated at 125 can't be added; one
// validated lower adds as a resubmission and its card shows the exact XP it would gain.
//
// app gives: S, title, tracks, catalog, bySlug, done, wip, lv, render().

import {MAX_MARK} from "./levels.js";
import {rel, tracksOf, prevMark} from "./coverage.js";
import {newRow} from "./store.js";
import {$, esc, fmt, SHORT, chip, setHTML} from "./util.js";

let app = null;
let tab = "all", search = "";

export function renderCatalog(a) {
  app = a;
  const {S, title, tracks, catalog, lv} = app, bar = $("catTabs");
  if (bar.dataset.title !== title.id) {   // the tabs follow the chosen title
    bar.dataset.title = title.id;
    if (tab !== "all" && tab !== "none" && !tracks.some(t => t.label === tab)) tab = "all";
    bar.innerHTML = [["all", "All"]].concat(tracks.map(t => [t.label, SHORT(t.label)]), [["none", "Counts for nothing"]])
      .map(([k, l]) => `<button class="tab ${k === tab ? "on" : ""}" data-f="${esc(k)}">${esc(l)}</button>`).join("");
  }
  const labels = c => tracksOf(c.tags, tracks);
  const inPlan = new Set(S.rows.map(r => r.slug));
  const list = catalog.filter(c => {
    if (search && !c.name.toLowerCase().includes(search) && !c.slug.toLowerCase().includes(search)) return false;
    if (tab === "all") return true;
    const t = labels(c).map(x => x.label);
    return tab === "none" ? t.length === 0 : t.includes(tab);
  }).sort((a, b) => labels(b).filter(t => !t.common).length - labels(a).filter(t => !t.common).length || a.name.localeCompare(b.name));
  $("catCount").textContent = `${list.length} of ${catalog.length}`;
  setHTML($("catList"), list.map(c => {
    const p = prevMark(app.done, c.slug), here = inPlan.has(c.slug);
    let status = "", btn;
    if (p != null && p >= MAX_MARK) {
      status = `<span class="badge done">done · ${p}</span>`;
      btn = `<button class="add" disabled title="validated at ${p} — nothing left to gain">✓</button>`;
    } else if (p != null) {
      const plus = lv.earned(c.base_xp, MAX_MARK, false) - lv.earned(c.base_xp, p, false);
      const plusC = lv.earned(c.base_xp, MAX_MARK, true) - lv.earned(c.base_xp, p, false);
      status = `<span class="badge rs">done · ${p}</span><div class="gain">resubmit at ${MAX_MARK}: <b class="warn">+${fmt(plus)} XP</b> (+${fmt(plusC)} with coalition)</div>`;
      btn = `<button class="add rs" data-slug="${esc(c.slug)}" ${here ? "disabled" : ""} title="add a resubmission at ${MAX_MARK} (+${fmt(plus)} XP)">↻</button>`;
    } else {
      if (app.wip.has(c.slug)) status = `<span class="badge wip">in progress</span>`;
      btn = `<button class="add" data-slug="${esc(c.slug)}" ${here ? "disabled" : ""} title="${here ? "already in your plan" : "add to plan"}">+</button>`;
    }
    const t = labels(c);
    const name = c.url ? `<a class="pname" href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.name)}<span class="ext">↗</span></a>` : `<b>${esc(c.name)}</b>`;
    return `<div class="card ${here ? "inplan" : ""}">
      <div class="ch"><div class="nm">${name}
        <div class="meta">${fmt(c.base_xp)} XP${c.hours != null ? " · ~" + c.hours + "h" : ""} · ${c.solo ? "solo" : esc(c.members)}</div></div>${btn}</div>
      ${status ? `<div>${status}</div>` : ""}
      <div>${t.length ? t.map(tr => chip(tr, rel(c.tags, tr))).join("") : `<span class="meta">no ${esc(title.name)} rule · level only</span>`}</div>
    </div>`;
  }).join("") || `<div class="meta">no matches</div>`);
}

export function initCatalog(a) {
  app = a;
  $("catTabs").addEventListener("click", e => {
    const t = e.target.closest(".tab");
    if (!t) return;
    tab = t.dataset.f;
    $("catTabs").querySelectorAll(".tab").forEach(x => x.classList.toggle("on", x === t));
    renderCatalog(app);
  });
  $("search").addEventListener("input", e => { search = e.target.value.toLowerCase(); renderCatalog(app); });
  $("catList").addEventListener("click", e => {
    const t = e.target.closest("button.add");
    if (!t || t.disabled) return;
    const slug = t.dataset.slug, c = app.bySlug[slug];
    if (!c || app.S.rows.some(r => r.slug === slug)) return;
    app.S.rows.push(newRow(c, prevMark(app.done, slug), app.S.paceFactor));
    app.render();
  });
}
