// Boot: load the generic data files and /api/me, then route to the landing page, the first-visit wizard or
// the builder. The `app` object below is what the other modules share: data, the student's 42 data, the
// plan state (S), the last simulation (R) and a few actions.

import {api, loadData, onUnauthorized} from "./api.js";
import {levelModel} from "./levels.js";
import {simulate} from "./coverage.js";
import {Store, normalize, stored, emptyState, loadUi, saveUi, showStatus, bindPlanBar, refreshLists, exportPlan, readPlanFile} from "./store.js";
import {initSummary, renderSummary} from "./summary.js";
import {initChart, renderChart} from "./chart.js";
import {initPlan, renderPlan, renderFilters, matches, jumpTo} from "./plan.js";
import {initCatalog, renderCatalog} from "./catalog.js";
import {renderLanding} from "./landing.js";
import {runWizard} from "./wizard.js";
import {initSettings, renderSettings, closeSettings} from "./settings.js";
import {$, currentMonth, fmtWhen, hideTip} from "./util.js";

const app = {
  // generic data
  rules: null, catalog: [], bySlug: {}, commonCore: {}, lv: null,
  // the student's 42 data (from /api/me, never written to localStorage)
  me: null, done: {}, wip: new Set(), history: [],
  // the plan, its title, the last simulation, view prefs, persistence
  S: null, title: null, tracks: [], R: null, ui: loadUi(), store: null,

  /** Start level, start month and events: the student's overrides, else what 42 says today. */
  eff() {
    const {S, me} = app;
    return {startLevel: S.startLevel ?? (Number(me.level) || 0), startMonth: S.startMonth ?? currentMonth(), events: S.events ?? (Number(me.events) || 0)};
  },
  ctx() {
    const e = app.eff();
    return {lv: app.lv, bySlug: app.bySlug, done: app.done, tracks: app.tracks, startLevel: e.startLevel, startMonth: e.startMonth, deadline: app.S.deadline};
  },
  matches: row => matches(app, row),
  jumpTo: row => jumpTo(app, row),
  render,
  applyState,
  refresh,
  exportPlan: () => exportPlan(app.S, app.me.login, app.store.plan),
  clearPlan() {
    if (!confirm("Remove every project from the plan?")) return;
    app.S.rows = [];
    render();
  },
};

const SECTIONS = ["loading", "landing", "wizard", "app"];
function show(id) {
  SECTIONS.forEach(s => { $(s).hidden = s !== id; });
  $("planbar").hidden = id !== "app";
  $("who").hidden = id === "landing" || id === "loading";
}

function render() {
  const S = app.S;
  app.title = app.rules.titles[S.rncp];
  app.tracks = app.title.tracks;
  app.ui.filters = app.ui.filters.filter(f => f === "__none" || app.tracks.some(t => t.label === f));
  app.R = simulate(app.ctx(), S.rows);
  renderSummary(app);
  renderChart(app);
  renderFilters(app);
  renderPlan(app);
  renderCatalog(app);
  app.store.changed();
  saveUi(app.ui);
}

/** Replace the plan with a stored, imported or restored one. settled: it's already saved exactly like this. */
function applyState(raw, {settled = false} = {}) {
  const {rules, bySlug, done} = app;
  app.S = normalize(raw, {rules, bySlug, done, base: emptyState(rules, app.S ? app.S.rncp : rules.order[0])});
  if (settled) app.store.settle();
  render();
}

function setMe(me) {
  app.me = me;
  app.done = me.done || {};
  app.wip = new Set(me.in_progress || []);
  app.history = (me.history || []).map(h => {
    const c = app.bySlug[h.slug] || app.commonCore[h.slug] || {};
    return {...h, name: h.name || c.name || h.slug, base_xp: h.base_xp ?? c.base_xp ?? null};
  });
  $("who").textContent = me.login + (me.dev ? " · dev" : "");
  dataLine();
}

function dataLine(refreshing = false) {
  const el = $("dataLine");
  el.textContent = `Your 42 data: read ${fmtWhen(app.me.fetched_at)}` + (refreshing ? " · refreshing…" : "");
  el.title = "your level, validated projects and events, as read from 42. Settings → Refresh from 42 reads them again.";
}

/** Read the student's 42 data again (POST /api/me/refresh) and redraw. Throws the ApiError (e.g. cooldown). */
async function refresh() {
  dataLine(true);
  try {
    setMe(await api.post("/api/me/refresh"));    // the same payload as GET /api/me
    if (app.S) applyState(stored(app.S));   // rows of projects now validated at 125 drop out
  } finally {
    if (app.me) dataLine();
  }
}

function signedOut(code) {
  if (app.store) app.store.cancel();
  hideTip();
  closeSettings();
  renderLanding(code);
  show("landing");
}

function failed(e) {
  $("loadingMsg").textContent = `Something went wrong: ${e.message}. Reload the page to try again.`;
  show("loading");
}

let wired = false;
function openBuilder({settled = false, updatedAt = null} = {}) {
  if (!wired) {
    wired = true;
    initSummary(app);
    initChart(app);
    initPlan(app);
    initCatalog(app);
    initSettings(app);
    bindPlanBar(app);
    $("importFile").addEventListener("change", async e => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      try {
        const o = await readPlanFile(f);
        if (!o || !Array.isArray(o.rows)) throw new Error("it has no plan rows");
        applyState(o);
      } catch (err) {
        alert(`Not a valid plan file: ${err.message}`);
      }
    });
    addEventListener("scroll", hideTip, {passive: true});
  }
  show("app");
  if (settled) app.store.settle();
  render();
  if (app.store.server) { showStatus("saved", updatedAt); refreshLists(app); }
  else { showStatus("local"); $("pbRemote").hidden = true; }
}

async function boot() {
  onUnauthorized(err => signedOut(err.code));
  let me, data;
  try {
    me = await api.get("/api/me");
  } catch (e) {
    if (e.status !== 401) failed(e);   // 401: the landing page is already showing
    return;
  }
  try {
    data = await Promise.all([loadData("catalog"), loadData("rncp"), loadData("level_model"), loadData("common_core", {})]);
  } catch (e) {
    failed(e);
    return;
  }
  const [catalog, rules, model, commonCore] = data;
  Object.assign(app, {catalog, rules, commonCore, lv: levelModel(model), bySlug: Object.fromEntries(catalog.map(c => [c.slug, c]))});
  setMe(me);
  const consents = me.consents || {};
  app.store = new Store({
    login: me.login, server: !!consents.save, getState: () => stored(app.S),
    onStatus: showStatus, onRevision: () => refreshLists(app),
  });

  let start = null;
  if (!(consents.save && me.first_visit)) {
    try {
      start = await app.store.load(app.ui.plan);
    } catch (e) {
      if (e.status === 401) return;
      failed(e);
      return;
    }
  }
  if (start) {
    app.ui.plan = app.store.plan;
    app.S = normalize(start.state, {rules, bySlug: app.bySlug, done: app.done, base: emptyState(rules)});
    openBuilder({settled: true, updatedAt: start.updated_at});
  } else {
    show("wizard");
    const answers = await runWizard(app);
    app.store.server = !!(app.me.consents || {}).save;
    app.S = {...emptyState(rules, answers.rncp), ...answers};   // a new plan starts empty
    openBuilder();
    if (app.store.server) { await app.store.push({snapshot: true}); refreshLists(app); }
  }
  renderSettings(app);
  if (me.stale) refresh().catch(() => { /* the saved copy stays on screen; Settings can retry */ });
}

boot();
