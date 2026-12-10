// node --test 'web/js/*.test.js': the plan state. Plans exported by the first version (format v3) must import,
// a stored plan keeps no 42 data unless the student typed it in, and a failed save is tried again.

import {test} from "node:test";
import assert from "node:assert/strict";
import {api, ApiError} from "./api.js";
import {normalize, stored, emptyState, newRow, Store} from "./store.js";

const rules = {order: ["37", "14"], titles: {"37": {id: "37", level: 21, tracks: []}, "14": {id: "14", level: 17, tracks: []}}};
const bySlug = {
  alpha: {slug: "alpha", base_xp: 10000, hours: 100, tags: []},
  beta: {slug: "beta", base_xp: 5000, hours: 50, tags: []},
  plain: {slug: "plain", base_xp: 3000, hours: 30, tags: []},
  delta: {slug: "delta", base_xp: 20000, hours: null, tags: []},
  shield: {slug: "shield", base_xp: 9000, hours: 90, tags: ["Security", "Unix & Kernel"]},
};
const done = {plain: 125, beta: 110};
const base = emptyState(rules);
const opts = {rules, bySlug, done, base};
const strip = S => S.rows.map(({id, ...r}) => r);

test("a new plan is empty, on the first title, following 42 for level, month and events", () => {
  assert.deepEqual(base, {v: 4, rncp: "37", target: 21, hoursPerWeek: 10, paceFactor: 1, deadline: null,
    startMonth: null, events: null, rows: []});
  assert.equal(emptyState(rules, "14").target, 17);
  assert.equal(emptyState(rules, "99").rncp, "37");
});

test("a plan exported by the first version (format v3) imports", () => {
  const legacy = {
    v: 3, rncp: "14", startLevel: 9.5, startMonth: "2026-11", hoursPerWeek: 8, deadline: "2027-11", target: 18, events: 4,
    filters: ["Security"], showHistory: true, exported_at: "2026-12-01T10:00:00.000Z", login: "dev-student", plan: "main",
    rows: [
      {slug: "alpha", mark: 125, bonus: true, hours: 40, submitBy: "2027-03"},
      {slug: "beta", mark: 125, bonus: false, hours: 20, submitBy: null},
      {slug: "gone", mark: 100, bonus: false, hours: 1, submitBy: null},       // no longer in the catalog
      {slug: "plain", mark: 100, bonus: false, hours: 5, submitBy: null},      // validated at 125: nothing to gain
      {slug: "delta", customSubmit: "2027-09", hours: "12"},                   // an older save's month field
    ],
  };
  const S = normalize(legacy, opts);
  assert.equal(S.v, 4);
  assert.equal(S.rncp, "14");
  assert.equal(S.target, 18);
  assert.equal(S.hoursPerWeek, 8);
  assert.equal(S.paceFactor, 1);
  assert.equal(S.deadline, "2027-11");
  // the start level, month and events described the export day: today's 42 data replaces them
  assert.equal(S.startLevel, undefined);
  assert.equal(S.startMonth, null);
  assert.equal(S.events, null);
  assert.deepEqual(strip(S), [
    {slug: "alpha", mark: 125, bonus: true, hours: 40, submitBy: "2027-03"},
    {slug: "beta", mark: 125, bonus: false, hours: 20, submitBy: null},
    {slug: "delta", mark: 100, bonus: false, hours: 12, submitBy: "2027-09"},
  ]);
  assert.equal(new Set(S.rows.map(r => r.id)).size, 3);
});

test("a v4 plan keeps the student's own overrides and an empty deadline", () => {
  const S = normalize({v: 4, rncp: "37", target: 21, hoursPerWeek: 0.1, paceFactor: 0.5, deadline: null,
    startLevel: 7.5, startMonth: "2027-02", events: 3.4, rows: [{slug: "alpha", mark: 110}]}, opts);
  assert.equal(S.startLevel, undefined, "the level always comes from 42");
  assert.equal(S.startMonth, "2027-02");
  assert.equal(S.events, 3);
  assert.equal(S.deadline, null);
  assert.equal(S.hoursPerWeek, 0.5);                 // at least half an hour a week
  assert.equal(S.paceFactor, 0.5);
  assert.deepEqual(strip(S), [{slug: "alpha", mark: 110, bonus: false, hours: 50, submitBy: null}]);   // default hours × pace
  const back = normalize(stored(S), opts);
  assert.deepEqual(stored(back), stored(S));
});

test("bad input falls back to the defaults", () => {
  assert.equal(normalize(null, opts), base);
  assert.equal(normalize({rows: "nope"}, opts), base);
  const S = normalize({rncp: "999", rows: []}, opts);
  assert.equal(S.rncp, "37");
  assert.equal(S.target, 21);
  assert.equal(normalize({v: 4, rncp: "14", rows: []}, opts).target, 17);   // no target: the title's level
  assert.equal(normalize({v: 4, paceFactor: 50, startMonth: "soon", rows: []}, opts).paceFactor, 5);
  assert.equal(normalize({v: 4, startMonth: "soon", rows: []}, opts).startMonth, null);
});

test("stored() drops row ids and keeps the shape", () => {
  const S = normalize({v: 4, rows: [{slug: "alpha", mark: 100, bonus: true, hours: 3, submitBy: "2027-01"}]}, opts);
  assert.deepEqual(stored(S), {v: 4, rncp: "37", target: 21, hoursPerWeek: 10, paceFactor: 1, deadline: null,
    startMonth: null, events: null, rows: [{slug: "alpha", mark: 100, bonus: true, hours: 3, submitBy: "2027-01"}]});
});

test("a new row: 100, or 125 for a resubmission or a Security project, and the paced default hours", () => {
  const a = newRow(bySlug.alpha, null, 0.8), b = newRow(bySlug.beta, 110, 1);
  assert.deepEqual({...a, id: undefined}, {id: undefined, slug: "alpha", mark: 100, bonus: false, hours: 80, submitBy: null});
  assert.equal(b.mark, 125);
  assert.equal(b.hours, 50);
  assert.notEqual(a.id, b.id);
  assert.equal(newRow(bySlug.delta, null, 1).hours, 0);
  assert.equal(newRow(bySlug.shield, null, 1).mark, 125);
});

test("a failed server save is tried again: unchanged state still counts as unsaved", async t => {
  const put = api.put, sent = [];
  t.after(() => { api.put = put; });
  let fail = true;
  api.put = async (path, body) => {
    sent.push(path);
    if (fail) throw new ApiError(400, "bad_request", "at most 20 plans per student");
    return {name: "main", updated_at: "2027-01-15T08:00:00Z", revision: null};
  };
  const statuses = [];
  const store = new Store({login: "dev-student", server: true, getState: () => ({v: 4, rows: []}),
    onStatus: (kind, info) => statuses.push([kind, info])});
  store.settle();
  assert.equal(store.dirty, false);
  assert.equal(await store.push(), false);
  assert.deepEqual(statuses.at(-1), ["error", "at most 20 plans per student"]);
  assert.equal(store.error, "at most 20 plans per student");
  assert.equal(store.dirty, true, "a page exit or a flush saves again");
  fail = false;
  await store.flush();
  assert.deepEqual(sent, ["/api/plans/main", "/api/plans/main"]);
  assert.equal(store.dirty, false);
  assert.deepEqual(statuses.at(-1), ["saved", "2027-01-15T08:00:00Z"]);
  store.changed();                                    // same state, now saved: nothing to do
  assert.equal(store.dirty, false);
  fail = true;
  await store.push();
  store.cancel();                                     // e.g. the plan was just deleted: nothing to retry
  assert.equal(store.dirty, false);
});

test("after a failed save, the next render saves the same state again", async t => {
  const put = api.put;
  t.after(() => { api.put = put; });
  api.put = async () => { throw new ApiError(0, "network", "the server can't be reached"); };
  const store = new Store({login: "dev-student", server: true, getState: () => ({v: 4, rows: []}), onStatus: () => {}});
  await store.push();
  store.changed();
  assert.notEqual(store.timer, null, "a new save is scheduled");
  store.cancel();
});
