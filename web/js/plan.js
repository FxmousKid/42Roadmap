// The plan table: drag rows to reorder, mark (100–125), coalition toggle, hours, submit-by month ("+ set month"
// / ×), "Sort by submit month", intra links, read-only categories, the remove-impact card on ✕, and the
// category filter pills above it (view only: the chart dims, every total still counts the whole plan).
//
// app gives: S, R, title, tracks, ui, lv, bySlug, done, wip, ctx(), eff(), matches(row), render().

import {MAX_MARK} from "./levels.js";
import {rel, tracksOf, prevMark, dated, removeImpact, paceEstimateM} from "./coverage.js";
import {$, YM, esc, fmt, ymNum, mlabelM, colOf, SHORT, GREY, chip, setHTML, showTip, hideTip} from "./util.js";

let app = null;
const rowOf = id => app.S.rows.find(r => r.id === id);
const tagsOf = slug => (app.bySlug[slug] || {}).tags;

/** Does a row pass the category filter pills? */
export function matches(a, row) {
  if (!a.ui.filters.length) return true;
  const t = tracksOf(tagsOf(row.slug), a.tracks).map(x => x.label);
  return a.ui.filters.some(f => f === "__none" ? t.length === 0 : t.includes(f));
}

export function renderFilters(a) {
  app = a;
  const {S, ui, tracks} = app;
  const labelsOf = r => tracksOf(tagsOf(r.slug), tracks).map(x => x.label);
  const count = f => S.rows.filter(r => { const t = labelsOf(r); return f === "__none" ? t.length === 0 : t.includes(f); }).length;
  const shown = S.rows.filter(r => matches(app, r)).length;
  const F = tracks.map(t => [t.label, SHORT(t.label), colOf(t.label)]).concat([["__none", "Counts for nothing", GREY]]);
  setHTML($("filters"), `<span class="flabel">Filter your plan</span>`
    + `<button class="fpill ${ui.filters.length ? "" : "on"}" data-filter="__all" data-c="#6aa8ff">All <span class="cnt">${S.rows.length}</span></button>`
    + F.map(([k, l, c]) => {
      const n = count(k);
      return `<button class="fpill ${ui.filters.includes(k) ? "on" : ""} ${n ? "" : "empty"}" data-filter="${esc(k)}" data-c="${c}"><span class="dot"></span>${esc(l)} <span class="cnt">${n}</span></button>`;
    }).join("")
    + (ui.filters.length ? `<span class="shown">showing ${shown} of ${S.rows.length} — chart dims the rest; totals still count the whole plan</span>` : ""));
}

function subHTML(row) {
  if (!dated(row)) return `<button class="setm" data-id="${row.id}" title="give this project a submit-by month">+ set month</button>`;
  return `<input type="month" class="dt submit" data-id="${row.id}" value="${esc(row.submitBy)}" title="submit by the end of this month">`
    + `<button class="ic clr" data-id="${row.id}" title="clear the month (back to not scheduled)">×</button>`;
}
function tagCell(slug) {
  const tags = tagsOf(slug), t = tracksOf(tags, app.tracks);
  return t.length ? t.map(tr => chip(tr, rel(tags, tr))).join("")
    : `<span class="meta" title="GCC doesn't count this project for any ${esc(app.title.name)} rule — it only adds level">no ${esc(app.title.name)} rule</span>`;
}
function rowHTML(row) {
  const c = app.bySlug[row.slug], p = prevMark(app.done, row.slug);
  const link = c.url ? `<a class="pname" href="${esc(c.url)}" target="_blank" rel="noopener" title="Open ${esc(c.name)} on the 42 intra">${esc(c.name)}<span class="ext">↗</span></a>`
    : `<span class="pname">${esc(c.name)}</span>`;
  const badge = p != null ? `<span class="badge rs" title="already validated at ${p} — only the XP above ${p} counts">resubmit · was ${p}</span>`
    : app.wip.has(row.slug) ? `<span class="badge wip">in progress</span>` : "";
  const meta = [fmt(c.base_xp) + " XP base"].concat(c.hours != null ? [`~${c.hours}h nominal`] : []).join(" · ");
  return `<tr data-id="${row.id}">
    <td class="dragcell"><span class="drag" draggable="true" data-id="${row.id}" title="drag to reorder">⠿</span></td>
    <td class="pcell"><div class="pline">${link}</div><div class="meta">${badge}${meta}</div></td>
    <td class="n"><input class="mk mark" data-id="${row.id}" type="number" value="${esc(row.mark)}" min="0" max="${MAX_MARK}" title="100 = pass, 101–125 = subject bonus (+1% of base XP per point)"></td>
    <td><button class="sw bonus" data-id="${row.id}" title="coalition bonus ×1.042 (separate from the mark)" aria-label="coalition bonus"></button></td>
    <td class="n"><input class="hr hours" data-id="${row.id}" type="number" value="${esc(row.hours)}" min="0"></td>
    <td class="n c-xp"></td>
    <td class="n c-lvl"></td>
    <td class="subcell c-sub"></td>
    <td class="tcell c-tags"></td>
    <td><button class="ic rm-btn" data-id="${row.id}" aria-label="Remove ${esc(c.name)}">✕</button></td>
  </tr>`;
}
function updateRow(tr, row) {
  const act = document.activeElement, s = app.R.byId.get(row.id);
  const p = prevMark(app.done, row.slug), xc = tr.querySelector(".c-xp");
  if (p != null && s.xp <= 0) {
    xc.innerHTML = `<span class="warn" title="a resubmission only pays above the mark you already have (${p})">0 · ≤${p}</span>`;
    xc.title = "";
  } else {
    xc.textContent = (p != null ? "+" : "") + fmt(s.xp);
    xc.title = p != null ? `${p} → ${row.mark}: only the difference counts` : "";
  }
  const lv = tr.querySelector(".c-lvl");
  lv.innerHTML = `<b>${s.level.toFixed(2)}</b>`;
  lv.title = `${s.prevLevel.toFixed(2)} → ${s.level.toFixed(2)} · #${s.k} in submit order` + (dated(row) ? "" : " (not scheduled: after every dated project, in table order)");
  const sub = tr.querySelector(".c-sub");
  if (!sub.contains(act)) sub.innerHTML = subHTML(row);
  sub.classList.toggle("late", s.late);
  setHTML(tr.querySelector(".c-tags"), tagCell(row.slug));
  tr.querySelector(".bonus").classList.toggle("on", row.bonus);
  const mk = tr.querySelector(".mark"), hr = tr.querySelector(".hours");
  if (mk !== act) mk.value = row.mark;
  if (hr !== act) hr.value = row.hours;
  tr.hidden = !matches(app, row);
}

export function renderPlan(a) {
  app = a;
  const {S, R} = app, b = $("planBody");
  const have = [...b.children].map(tr => tr.dataset.id).join(), want = S.rows.map(r => r.id).join();
  if (have !== want) b.innerHTML = S.rows.map(rowHTML).join("");   // structure changed: rebuild
  S.rows.forEach((row, i) => updateRow(b.children[i], row));        // otherwise update in place (keeps focus while typing)
  $("planCount").textContent = `${S.rows.length} projects · ${fmt(R.totalHours)}h`;
  $("sortBtn").hidden = !S.rows.some((r, i) => R.steps[i].row !== r);
  $("planEmpty").hidden = S.rows.length > 0;
}

/** Scroll to a row and flash it (clicking a dot on the chart). */
export function jumpTo(a, row) {
  if (!matches(a, row)) { a.ui.filters = []; a.render(); }
  const tr = document.querySelector(`#planBody tr[data-id="${row.id}"]`);
  if (!tr) return;
  tr.scrollIntoView({block: "center", behavior: "smooth"});
  tr.classList.remove("flash");
  void tr.offsetWidth;   // restart the animation
  tr.classList.add("flash");
}

// ---------- remove impact (hover ✕) ----------
function removalTip(id) {
  const imp = removeImpact(app.ctx(), app.S.rows, id);
  if (!imp) return "";
  const {row, now, without: w} = imp, c = app.bySlug[row.slug], target = app.S.target, name = esc(app.title.name);
  let h = `<div class="tt-h">Remove ${esc(c.name)}?</div>`;
  h += `<div>End level <b>${now.endLevel.toFixed(2)} → ${w.endLevel.toFixed(2)}</b> <span class="bad">(−${(now.endLevel - w.endLevel).toFixed(2)})</span></div>`;
  if (now.endLevel >= target && w.endLevel < target) h += `<div class="bad">⚠ drops you below the level-${esc(target)} target</div>`;
  else if (w.endLevel >= target) h += `<div class="ok">✓ still reaches level ${esc(target)}</div>`;
  else h += `<div class="warn">already short of level ${esc(target)}</div>`;
  h += `<div class="sep"></div>`;
  if (!imp.tracks.length) h += `<div class="meta">Counts toward no ${name} rule — only XP/level.</div>`;
  imp.tracks.forEach(({tr: t, before: a, after: b, okBefore, okAfter}) => {
    const parts = `${a.proj}→${b.proj} of ${t.proj} proj` + (t.xp != null ? ` · ${fmt(a.xp)}→${fmt(b.xp)} of ${fmt(t.xp)} XP` : "");
    if (okBefore && !okAfter) h += `<div class="bad">⚠ puts <b>${esc(SHORT(t.label))}</b> under quota — ${parts}</div>`;
    else if (!okBefore) h += `<div class="warn">${esc(SHORT(t.label))} already under quota — ${parts}</div>`;
    else h += `<div class="ok">✓ ${esc(SHORT(t.label))} still met — ${parts}</div>`;
  });
  const e = app.eff(), hw = app.S.hoursPerWeek;
  const pa = paceEstimateM(e.startMonth, now.totalHours, hw), pb = paceEstimateM(e.startMonth, w.totalHours, hw);
  h += `<div class="sep"></div><div class="meta">Frees ~${fmt(Number(row.hours) || 0)}h`
    + (pa !== pb ? ` · at your pace ≈ ${mlabelM(pa)} → ${mlabelM(pb)}` : "")
    + (dated(row) ? ` · was due ${mlabelM(ymNum(row.submitBy))}` : "") + `</div>`;
  return h;
}

// ---------- wiring (once) ----------
export function initPlan(a) {
  app = a;
  const body = $("planBody");
  const onField = e => {
    const t = e.target, row = rowOf(t.dataset.id);
    if (!row) return;
    if (t.classList.contains("mark")) { row.mark = t.value === "" ? 0 : +t.value; app.render(); }
    else if (t.classList.contains("hours")) { row.hours = t.value === "" ? 0 : +t.value; app.render(); }
    else if (t.classList.contains("submit") && e.type === "change") { row.submitBy = YM.test(t.value) ? t.value : null; t.blur(); app.render(); }
  };
  body.addEventListener("input", onField);
  body.addEventListener("change", onField);
  // leaving an empty month input (opened from "+ set month") puts the button back
  body.addEventListener("focusout", e => {
    const t = e.target;
    if (t.classList.contains("submit") && !t.value) setTimeout(() => { const r = rowOf(t.dataset.id); if (r && !dated(r)) app.render(); }, 0);
  });
  body.addEventListener("click", e => {
    const t = e.target.closest("button");
    if (!t) return;
    const id = t.dataset.id, row = rowOf(id);
    if (!row) return;
    if (t.classList.contains("bonus")) { row.bonus = !row.bonus; app.render(); }
    else if (t.classList.contains("rm-btn")) { hideTip(); app.S.rows = app.S.rows.filter(r => r.id !== id); app.render(); }
    else if (t.classList.contains("clr")) { row.submitBy = null; app.render(); }
    else if (t.classList.contains("setm")) {
      // swap the button for a month input; nothing is stored until a month is actually picked
      const cell = t.parentNode;
      cell.innerHTML = `<input type="month" class="dt submit" data-id="${id}" value="">`;
      const inp = cell.firstChild;
      inp.focus();
      try { inp.showPicker(); } catch { /* not every browser has a picker */ }
    }
  });
  body.addEventListener("mouseover", e => {
    const rm = e.target.closest(".rm-btn");
    if (rm) showTip(removalTip(rm.dataset.id), rm.getBoundingClientRect());
  });
  body.addEventListener("mouseout", e => {
    const from = e.target.closest(".rm-btn");
    if (from && !from.contains(e.relatedTarget)) hideTip();
  });
  $("filters").addEventListener("click", e => {
    const t = e.target.closest(".fpill");
    if (!t) return;
    const f = t.dataset.filter, ui = app.ui;
    if (f === "__all") ui.filters = [];
    else ui.filters = ui.filters.includes(f) ? ui.filters.filter(x => x !== f) : ui.filters.concat([f]);
    app.render();
  });
  $("sortBtn").addEventListener("click", () => { app.S.rows = app.R.steps.map(s => s.row); app.render(); });
  wireDrag(body);
}

// ---------- drag to reorder ----------
function wireDrag(body) {
  let dragId = null;
  const clearDrop = () => body.querySelectorAll("tr").forEach(r => r.classList.remove("drop-above", "drop-below"));
  const end = () => { dragId = null; clearDrop(); body.querySelectorAll("tr.dragging").forEach(r => r.classList.remove("dragging")); };
  body.addEventListener("dragstart", e => {
    const h = e.target.closest(".drag");
    if (!h) return;
    hideTip();
    dragId = h.dataset.id;
    e.dataTransfer.effectAllowed = "move";
    try { e.dataTransfer.setData("text/plain", dragId); } catch { /* some browsers refuse custom data */ }
    const tr = h.closest("tr");
    if (tr) { tr.classList.add("dragging"); try { e.dataTransfer.setDragImage(tr, 14, 14); } catch { /* default image */ } }
  });
  body.addEventListener("dragend", end);
  body.addEventListener("dragover", e => {
    if (dragId == null) return;
    const tr = e.target.closest("tr");
    if (!tr) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    const rect = tr.getBoundingClientRect(), after = (e.clientY - rect.top) > rect.height / 2;
    clearDrop();
    if (tr.dataset.id !== dragId) tr.classList.add(after ? "drop-below" : "drop-above");
  });
  body.addEventListener("drop", e => {
    if (dragId == null) return;
    const tr = e.target.closest("tr");
    if (!tr) { end(); return; }
    e.preventDefault();
    const rows = app.S.rows, targetId = tr.dataset.id, rect = tr.getBoundingClientRect(), after = (e.clientY - rect.top) > rect.height / 2;
    const from = rows.findIndex(r => r.id === dragId);
    if (from < 0 || targetId === dragId) { end(); return; }
    const [moved] = rows.splice(from, 1);
    let to = rows.findIndex(r => r.id === targetId);
    if (to < 0) rows.push(moved); else { if (after) to++; rows.splice(to, 0, moved); }
    end();
    app.render();
  });
}
