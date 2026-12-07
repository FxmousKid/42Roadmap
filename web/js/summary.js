// The top of the builder: the RNCP title selector, the level gauge, the stats row, the effort · deadline ·
// target panel, and the requirement coverage meters next to the chart.
//
// app gives: S, R, rules, title, tracks, lv, bySlug, eff(), render(), exportPlan(), clearPlan().

import {defaultHours} from "./levels.js";
import {allMet, effortStats, ruleOk} from "./coverage.js";
import {$, YM, esc, fmt, mlabelM, colOf, SHORT, setHTML} from "./util.js";

export function renderSummary(app) {
  renderHeader(app);
  renderStats(app);
  renderCoverage(app);
  syncInputs(app);
}

function renderHeader({S, rules, title}) {
  $("title").textContent = title.name;
  setHTML($("trackLine"), title.tracks.filter(t => !t.common).map(t => `<span class="tcol" data-c="${colOf(t.label)}">${esc(t.label)}</span>`).join("<i>·</i>")
    + `<i>·</i>level ${title.level} · ${title.events} events`);
  $("rncpSeg").innerHTML = rules.order.map(id => {
    const t = rules.titles[id];
    return `<button class="${id === S.rncp ? "on" : ""}" data-rncp="${esc(id)}" title="${esc(t.tracks_label)} — level ${t.level}, ${t.events} events">${esc(t.name)}`
      + `<small>${esc(t.tracks.filter(x => !x.common).map(x => SHORT(x.label)).join(" · "))}</small></button>`;
  }).join("");
  $("covTitle").textContent = title.name;
}

function renderStats(app) {
  const {S, R, title} = app, e = app.eff(), dl = R.deadlineM, n = S.rows.length, hw = S.hoursPerWeek;
  const lvlOk = R.endLevel >= S.target, evOk = e.events >= title.events, late = R.steps.filter(s => s.late).length;
  const ef = effortStats({startMonth: e.startMonth, deadline: S.deadline, hoursPerWeek: hw}, R);
  // gauge: level today → end of plan, against the target
  const top = Math.max(S.target, R.endLevel) * 1.04, pct = v => Math.max(0, Math.min(100, 100 * v / top));
  setHTML($("gauge"), `<div class="k">Level at the end of this plan</div>
    <div class="big ${lvlOk ? "ok" : ""}">${R.endLevel.toFixed(2)}<small>/ ${esc(S.target)}</small></div>
    <div class="s">${e.startLevel.toFixed(2)} today → ${R.endLevel.toFixed(2)} · ${lvlOk ? `<span class="ok">target reached ✓</span>`
      : `<span class="warn">${(S.target - R.endLevel).toFixed(2)} levels short (${fmt(app.lv.xpAt(S.target) - app.lv.xpAt(R.endLevel))} XP)</span>`}</div>
    <div class="gbar"><div class="fill" data-l="${pct(e.startLevel)}" data-w="${pct(R.endLevel) - pct(e.startLevel)}"></div><div class="now" data-w="${pct(e.startLevel)}"></div><div class="tick" data-l="${pct(S.target)}" title="target ${esc(S.target)}"></div></div>
    <div class="gscale"><span>0</span><span>today ${e.startLevel.toFixed(2)}</span><span>target ${esc(S.target)}</span></div>`);
  const stat = (k, v, cls, s, t) => `<div class="kpi"${t ? ` title="${esc(t)}"` : ""}><div class="k">${k}</div><div class="v ${cls || ""}">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;
  $("statRow").innerHTML =
    stat("Scheduled", `${R.nDated}/${n}`, late ? "bad" : (n && R.nDated === n ? "ok" : ""),
      late ? `${late} due after the deadline` : R.lastM != null ? `last submit ${mlabelM(R.lastM)}` : "set submit months in the plan",
      "projects you've given a submit-by month")
    + (dl != null ? stat("Deadline", mlabelM(dl), "", `${Math.round(ef.weeksAvail)} weeks from start`)
      : stat("Deadline", "none", "", "optional · set one to see the pace needed"))
    + stat("Total effort", fmt(R.totalHours) + "h", "", `≈ ${(R.totalHours / Math.max(hw, 0.1) / 4.345).toFixed(1)} mo at ${esc(hw)} h/wk`)
    + stat("At your pace", "≈ " + mlabelM(ef.estM), dl == null ? "" : ef.estOk ? "ok" : "bad",
      dl == null ? "estimate · worked back to back" : `estimate · ${ef.estOk ? (dl - ef.estM) + " mo before" : (ef.estM - dl) + " mo after"} deadline`,
      "total hours ÷ hours per week, worked back to back from the start month. A stat only: it never sets a project's date.")
    + (dl != null ? stat("Pace needed", ef.pace.toFixed(1) + " h/wk", ef.paceOk ? "ok" : "bad", ef.paceOk ? "your effort covers it" : `+${(ef.pace - hw).toFixed(1)} h/wk vs now`)
      : stat("Pace needed", "—", "", "set a deadline to see it"))
    + stat("Events", `${e.events}/${title.events}`, evOk ? "ok" : "warn", evOk ? "✓" : `${title.events - e.events} more · attendance only`);
}

function meter(tr, cv) {
  const ok = ruleOk(tr, cv);
  const xpline = tr.xp != null ? `<div class="xp ${cv.xp >= tr.xp ? "ok" : "warn"}">${fmt(cv.xp)} / ${fmt(tr.xp)} XP</div>` : "";
  const w = tr.xp != null ? Math.min(100, 50 * Math.min(1, cv.proj / tr.proj) + 50 * Math.min(1, cv.xp / tr.xp)) : Math.min(100, 100 * cv.proj / tr.proj);
  return `<div class="meter" data-c="${colOf(tr.label)}"><div class="top"><span class="lbl tcol">${esc(tr.label)}</span><span class="${ok ? "ok" : "warn"}">${cv.proj} / ${tr.proj} proj ${ok ? "✓" : ""}</span></div>
    <div class="bar"><div class="fill" data-w="${w}"></div></div>${xpline}</div>`;
}

function renderCoverage(app) {
  const {S, R, title, tracks} = app, e = app.eff();
  const evOk = e.events >= title.events, lvOk = R.endLevel >= S.target;
  let h = tracks.filter(t => !t.common).map(t => meter(t, R.cov[t.label])).join("");
  h += `<div class="covsep"></div>` + tracks.filter(t => t.common).map(t => meter(t, R.cov[t.label])).join("");
  h += `<div class="covsep"></div>`;
  h += `<div class="meter" data-c="#f778ba"><div class="top"><span class="lbl tcol">Events</span><span class="${evOk ? "ok" : "warn"}">${e.events} / ${title.events} ${evOk ? "✓" : "— attendance only"}</span></div>`
    + `<div class="bar"><div class="fill" data-w="${Math.min(100, 100 * e.events / title.events)}"></div></div></div>`;
  h += `<div class="meter" data-c="${lvOk ? "#3fb950" : "#e3b341"}"><div class="top"><span class="lbl">Level</span><span class="${lvOk ? "ok" : "warn"}">${R.endLevel.toFixed(2)} / ${esc(S.target)} ${lvOk ? "✓" : ""}</span></div>`
    + `<div class="bar"><div class="fill" data-w="${Math.min(100, 100 * R.endLevel / S.target)}"></div></div></div>`;
  const ok = allMet(title, R, {events: e.events, target: S.target});
  h += `<div class="covall"><span class="pill ${ok ? "ok" : "bad"}">${ok ? "All " + esc(title.name) + " rules met ✓" : "Not all rules met yet"}</span></div>`;
  setHTML($("coverage"), h);
}

/** Put the state into the effort panel (never over the field being typed in). */
function syncInputs(app) {
  const {S} = app, e = app.eff(), act = document.activeElement;
  const set = (id, v) => { const el = $(id); if (el !== act) el.value = v ?? ""; };
  set("startLevel", e.startLevel);
  set("startMonth", e.startMonth);
  set("hoursWeek", S.hoursPerWeek);
  set("hoursRange", S.hoursPerWeek);
  set("paceFactor", S.paceFactor);
  set("deadline", S.deadline || "");
  set("target", S.target);
  set("events", e.events);
  document.querySelectorAll("#effort [data-reset]").forEach(b => { b.hidden = S[b.dataset.reset] == null; });
  $("deadlineClr").hidden = !S.deadline;
}

/** A new pace factor rescales every row whose hours are still the default; hours typed by hand stay. */
function setPaceFactor(app, f) {
  const {S} = app;
  S.rows.forEach(r => {
    const c = app.bySlug[r.slug];
    if (c && r.hours === defaultHours(c, S.paceFactor)) r.hours = defaultHours(c, f);
  });
  S.paceFactor = f;
}

export function initSummary(app) {
  $("rncpSeg").addEventListener("click", e => {
    const t = e.target.closest("[data-rncp]");
    if (!t) return;
    const S = app.S, id = t.dataset.rncp;
    if (id === S.rncp) return;
    const was = app.rules.titles[S.rncp];
    if (!was || S.target === was.level) S.target = app.rules.titles[id].level;   // follow the title's level unless you set your own
    S.rncp = id;
    app.ui.filters = [];
    app.render();
  });
  const onField = e => {
    const t = e.target, S = app.S, v = t.value, done = e.type === "change";
    const n = parseFloat(v);
    switch (t.id) {
      case "startLevel":
        if (v !== "" && isFinite(+v)) S.startLevel = +v; else if (done) S.startLevel = null; else return;
        break;
      case "startMonth":
        if (YM.test(v)) S.startMonth = v; else if (done) S.startMonth = null; else return;
        break;
      case "deadline":
        if (YM.test(v)) S.deadline = v; else if (done) S.deadline = null; else return;
        break;
      case "hoursWeek": case "hoursRange":
        if (!(n > 0)) return;
        S.hoursPerWeek = n;
        $(t.id === "hoursWeek" ? "hoursRange" : "hoursWeek").value = n;
        break;
      case "paceFactor":
        if (!(n > 0)) return;
        setPaceFactor(app, Math.min(5, Math.max(0.1, n)));
        break;
      case "target":
        if (!(n > 0)) return;
        S.target = n;
        break;
      case "events":
        if (v !== "") S.events = Math.max(0, parseInt(v, 10) || 0); else if (done) S.events = null; else return;
        break;
      default:
        return;
    }
    app.render();
  };
  $("effort").addEventListener("input", onField);
  $("effort").addEventListener("change", onField);
  $("effort").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.reset) { app.S[b.dataset.reset] = null; app.render(); }
    else if (b.id === "deadlineClr") { app.S.deadline = null; app.render(); }
    else if (b.id === "exportBtn") app.exportPlan();
    else if (b.id === "importBtn") $("importFile").click();
    else if (b.id === "clearBtn") app.clearPlan();
  });
}
