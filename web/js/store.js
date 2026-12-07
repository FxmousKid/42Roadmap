// Plan state and where it lives. With the save consent, plans autosave to the server (named plans, revisions,
// snapshots). Without it, only the plan itself is kept in this browser's localStorage, never any 42 data.

import {api} from "./api.js";
import {MAX_MARK, defaultHours} from "./levels.js";
import {YM, $, esc, fmtWhen, download} from "./util.js";

export const NAME_OK = /^(?=.*[A-Za-z0-9])[A-Za-z0-9 _.\-]{1,60}$/;   // a name made of dots only would break the URL
const MAX_STATE_BYTES = 256 * 1024;
const UI_KEY = "42roadmap:ui";
const planKey = login => `42roadmap:plan:${login}`;
const planPath = name => `/api/plans/${encodeURIComponent(name)}`;

// ---------- the plan state ----------
// {v: 4, rncp, target, hoursPerWeek, paceFactor, deadline, startLevel, startMonth, events,
//  rows: [{slug, mark, bonus, hours, submitBy}]}
// deadline and submitBy are "YYYY-MM" or null. startLevel, startMonth and events are the student's own
// overrides; null means "today, as 42 says" (level and events from /api/me, the current month). So a stored
// plan holds no 42 data unless the student typed it in.

let lastId = 0;
const rowId = () => "r" + (++lastId);

/** A row for a project added from the catalog: 125 for a resubmission or a Security project (their bonus parts
 *  are usually done), else 100. */
export function newRow(project, prevMark, paceFactor) {
  const security = (project.tags || []).includes("Security");
  return {id: rowId(), slug: project.slug, mark: prevMark != null || security ? MAX_MARK : 100, bonus: false,
    hours: defaultHours(project, paceFactor), submitBy: null};
}

export function emptyState(rules, rncp) {
  const id = rules.titles[rncp] ? String(rncp) : rules.order[0];
  return {v: 4, rncp: id, target: rules.titles[id].level, hoursPerWeek: 10, paceFactor: 1, deadline: null,
    startLevel: null, startMonth: null, events: null, rows: []};
}

const num = (v, d) => (typeof v === "number" || (typeof v === "string" && v !== "")) && isFinite(+v) ? +v : d;

/**
 * Any stored, imported or restored plan → a clean state (base gives the defaults). Rows of unknown projects,
 * or of projects already validated at 125, are dropped. Plans exported by the first version (format v3)
 * import too: their start level, start month and events described the day of the export, so today's 42 data
 * replaces them.
 */
export function normalize(o, {rules, bySlug, done, base}) {
  if (!o || typeof o !== "object" || !Array.isArray(o.rows)) return base;
  const legacy = !(Number(o.v) >= 4);
  const rncp = rules.titles[o.rncp] ? String(o.rncp) : base.rncp;
  const paceFactor = Math.min(5, Math.max(0.1, num(o.paceFactor, base.paceFactor)));
  const override = (v, check) => legacy || v == null ? null : check(v);
  const maxed = slug => Object.hasOwn(done, slug) && Number(done[slug]) >= MAX_MARK;
  return {
    v: 4,
    rncp,
    target: num(o.target, rules.titles[rncp].level),
    hoursPerWeek: Math.max(0.5, num(o.hoursPerWeek, base.hoursPerWeek)),
    paceFactor,
    deadline: YM.test(o.deadline || "") ? o.deadline : null,
    startLevel: override(o.startLevel, v => num(v, null)),
    startMonth: override(o.startMonth, v => YM.test(v) ? v : null),
    events: override(o.events, v => { const n = num(v, null); return n == null ? null : Math.max(0, Math.round(n)); }),
    rows: o.rows.filter(r => r && bySlug[r.slug] && !maxed(r.slug)).map(r => ({
      id: rowId(), slug: r.slug, mark: num(r.mark, 100), bonus: !!r.bonus,
      hours: num(r.hours, defaultHours(bySlug[r.slug], paceFactor)),
      submitBy: [r.submitBy, r.customSubmit].find(v => YM.test(v || "")) || null,   // customSubmit: older saves
    })),
  };
}

/** The storable copy of a state (no row ids). */
export function stored(S) {
  return {
    v: 4, rncp: S.rncp, target: S.target, hoursPerWeek: S.hoursPerWeek, paceFactor: S.paceFactor, deadline: S.deadline,
    startLevel: S.startLevel, startMonth: S.startMonth, events: S.events,
    rows: S.rows.map(r => ({slug: r.slug, mark: r.mark, bonus: r.bonus, hours: r.hours, submitBy: r.submitBy})),
  };
}

// ---------- UI prefs: history fold, plan filters, last open plan (never 42 data) ----------
export function loadUi() {
  let o = null;
  try { o = JSON.parse(localStorage.getItem(UI_KEY) || "null"); } catch { o = null; }
  if (!o || typeof o !== "object") o = {};
  return {
    showHistory: !!o.showHistory,
    filters: Array.isArray(o.filters) ? o.filters.filter(x => typeof x === "string") : [],
    plan: typeof o.plan === "string" && NAME_OK.test(o.plan) ? o.plan : "main",
  };
}
export function saveUi(ui) {
  try { localStorage.setItem(UI_KEY, JSON.stringify(ui)); } catch { /* storage off or full: prefs are optional */ }
}
/** Remove everything this app keeps in the browser for a student (after "Delete everything"). */
export function forgetBrowser(login) {
  try { localStorage.removeItem(planKey(login)); localStorage.removeItem(UI_KEY); } catch { /* nothing to remove */ }
}

// ---------- export / import ----------
export function exportPlan(S, login, plan) {
  const day = new Date().toISOString().slice(0, 10);
  download(`42roadmap-${login}-${day}.json`, {...stored(S), exported_at: new Date().toISOString(), login, plan});
}
export async function readPlanFile(file) { return JSON.parse(await file.text()); }

// ---------- persistence ----------
export class Store {
  /**
   * getState() gives the storable state, onStatus(kind, info) shows "pending" / "saved" / "error" / "local",
   * onRevision() runs when a save added a version to the history.
   */
  constructor({login, server, getState, onStatus, onRevision}) {
    Object.assign(this, {login, server, getState, onStatus, onRevision});
    this.plan = "main";
    this.timer = null;
    this.lastJson = null;
    this.failed = false;     // the last server save failed: the next render, flush or page exit tries again
    this.error = "";         // and why
  }

  // browser-only mode: the plan and nothing else
  readLocal() {
    try { return JSON.parse(localStorage.getItem(planKey(this.login)) || "null"); } catch { return null; }
  }
  writeLocal(json) {
    try { localStorage.setItem(planKey(this.login), json); this.onStatus("local"); } catch { this.onStatus("error", "this browser refused to store the plan"); }
  }
  clearLocal() { try { localStorage.removeItem(planKey(this.login)); } catch { /* nothing stored */ } }

  /** The plan to start from: {state, updated_at}, or null when there is none yet (first visit). */
  async load(preferred) {
    if (!this.server) { const state = this.readLocal(); return state ? {state} : null; }
    for (const name of new Set([preferred, "main"])) {
      try { const j = await this.get(name); this.plan = name; return j; } catch (e) { if (e.status !== 404) throw e; }
    }
    const list = await this.plans();
    if (!list || !list.length) return null;
    this.plan = list[0].name;
    return this.get(this.plan);
  }

  /** Called after every render: saves (debounced on the server) when the plan really changed. */
  changed() {
    const json = JSON.stringify(this.getState());
    if (json === this.lastJson) return;
    this.lastJson = json;
    if (!this.server) { this.writeLocal(json); return; }
    this.onStatus("pending");
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.push(), 500);
  }
  /** Take the current state as already saved (right after loading it). */
  settle() { this.lastJson = JSON.stringify(this.getState()); }
  /** Drop what is waiting to be saved: the debounced save and a failed one. */
  cancel() { clearTimeout(this.timer); this.timer = null; this.failed = false; }
  get dirty() { return this.timer != null || this.failed; }

  /** Save now (server mode). snapshot forces a new version in the plan's history. */
  async push({snapshot = false, keepalive = false} = {}) {
    this.cancel();
    if (!this.server) return false;
    const state = this.getState(), json = JSON.stringify(state);
    this.lastJson = json;
    const bytes = new TextEncoder().encode(json).length;
    try {
      if (bytes > MAX_STATE_BYTES) throw new Error("the plan is too large to save");
      const j = await api.put(planPath(this.plan) + (snapshot ? "?snapshot=1" : ""), {state}, {keepalive: keepalive && bytes < 60000}) || {};
      this.failed = false;
      this.onStatus("saved", j.updated_at);
      if (j.revision && this.onRevision) this.onRevision();
      return true;
    } catch (e) {
      this.lastJson = null;   // not saved: the same state must not count as "unchanged" next time
      this.failed = true;
      this.error = e.message;
      this.onStatus("error", e.message);
      return false;
    }
  }
  async flush() { if (this.dirty) await this.push(); }

  /** Switch between server and browser-only storage (the save consent changed). */
  async setServer(on) {
    this.cancel();
    this.server = on;
    if (on) {
      this.plan = "main";
      if (await this.push({snapshot: true})) this.clearLocal();
    } else {
      this.lastJson = null;
      this.changed();
    }
  }

  get(name) { return api.get(planPath(name)); }
  plans() { return api.get("/api/plans"); }
  revisions() { return api.get(planPath(this.plan) + "/revisions"); }
  revision(id) { return api.get(`/api/revisions/${encodeURIComponent(id)}`); }
  del(name) { return api.del(planPath(name)); }
}

// ---------- status line ----------
export function showStatus(kind, info) {
  const el = $("storeStatus");
  el.title = kind === "local" ? "You chose not to save on the server, so this plan is kept in this browser only. Change it in Settings." : "";
  el.innerHTML = kind === "local" ? `<b class="warn">●</b> saved in this browser`
    : kind === "pending" ? `<b class="warn">●</b> saving…`
    : kind === "error" ? `<b class="bad">●</b> not saved: ${esc(info || "error")}`
    : `<b class="ok">●</b> saved <span class="t">${esc(info ? fmtWhen(info) : "")}</span>`;
}

// ---------- the plan bar (server mode): Plan menu, Save as, Snapshot, Delete, Versions ----------
// app gives: store, ui, S, applyState(raw state, {settled}) (settled: it's already saved as it is).

export function bindPlanBar(app) {
  $("planSel").addEventListener("change", e => openPlan(app, e.target.value));
  $("histSel").addEventListener("change", e => restore(app, e.target.value));
  $("saveAsBtn").addEventListener("click", () => saveAs(app));
  $("snapBtn").addEventListener("click", async () => { if (await app.store.push({snapshot: true})) refreshLists(app); });
  $("delPlanBtn").addEventListener("click", () => deletePlan(app));
  addEventListener("pagehide", () => { if (app.store.dirty) app.store.push({keepalive: true}); });
}

const planInfo = p => [p.summary, p.revisions != null ? `${p.revisions} versions` : "", p.updated_at ? `saved ${fmtWhen(p.updated_at)}` : ""]
  .filter(Boolean).join(" · ");

/** Refill the Plan and Versions menus (and show them only in server mode). */
export async function refreshLists(app) {
  const store = app.store;
  $("pbRemote").hidden = !store.server;
  if (!store.server) return;
  const [plans, revs] = await Promise.all([store.plans().catch(() => []), store.revisions().catch(() => [])]);
  const names = (plans || []).map(p => p.name);
  const list = names.includes(store.plan) ? plans : [{name: store.plan}].concat(plans || []);
  $("planSel").innerHTML = list.map(p =>
    `<option value="${esc(p.name)}"${p.name === store.plan ? " selected" : ""} title="${esc(planInfo(p))}">${esc(p.name)}</option>`).join("");
  const n = (revs || []).length;
  $("histSel").innerHTML = `<option value="">${n} saved version${n === 1 ? "" : "s"}</option>`
    + (revs || []).map(v => `<option value="${esc(v.id)}">${esc(fmtWhen(v.saved_at))}${v.summary ? " — " + esc(v.summary) : ""}</option>`).join("");
}

async function openPlan(app, name) {
  const store = app.store;
  try {
    await store.flush();
    const j = await store.get(name);
    store.plan = app.ui.plan = name;
    app.applyState(j.state, {settled: true});
    showStatus("saved", j.updated_at);
  } catch (e) {
    showStatus("error", e.message);
  }
  refreshLists(app);
}

async function saveAs(app) {
  const store = app.store;
  const name = (prompt("Save this plan as (letters, digits, space, _ . -):", store.plan === "main" ? "what-if" : store.plan + " copy") || "").trim();
  if (!name) return;
  if (!NAME_OK.test(name)) { alert("Plan names: letters, digits, space, _ . - (max 60, at least one letter or digit)."); return; }
  const previous = store.plan;
  store.plan = app.ui.plan = name;
  if (!(await store.push({snapshot: true}))) {
    // refused (too many plans, storage full...): stay on the previous plan, where the edits keep saving
    store.plan = app.ui.plan = previous;
    alert(`"${name}" was not saved: ${store.error}`);
    store.changed();
  }
  saveUi(app.ui);
  refreshLists(app);
}

async function deletePlan(app) {
  const store = app.store;
  if (!confirm(`Delete the plan "${store.plan}" and its history from the server?`)) return;
  store.cancel();
  try {
    await store.del(store.plan);
    const list = await store.plans();
    if (list && list.length) { await openPlan(app, list[0].name); return; }
    store.plan = app.ui.plan = "main";
    app.applyState({...stored(app.S), rows: []});   // the last plan is gone: start an empty one, same settings
    await store.push({snapshot: true});
  } catch (e) {
    showStatus("error", e.message);
  }
  refreshLists(app);
}

async function restore(app, id) {
  if (!id) return;
  const store = app.store;
  try {
    const v = await store.revision(id);
    if (v && confirm(`Restore "${store.plan}" to the version from ${fmtWhen(v.saved_at)}?\nThe current state is kept in the history first.`)) {
      await store.push({snapshot: true});
      app.applyState(v.state);
      await store.push({snapshot: true});
    }
  } catch (e) {
    showStatus("error", e.message);
  }
  $("histSel").value = "";
  refreshLists(app);
}
