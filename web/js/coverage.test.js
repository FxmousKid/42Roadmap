// node --test 'web/js/*.test.js': RNCP coverage and the plan model, on a small made-up catalog so every number
// can be worked out by hand from the formulas (earned = base × mark/100 × 1.042 with coalition; levels interpolate
// over data/level_model.json).

import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {levelModel} from "./levels.js";
import {rel, tracksOf, ruleOk, baseCoverage, sequence, simulate, paceEstimateM, effortStats, removeImpact, allMet, standing} from "./coverage.js";
import {ymNum} from "./util.js";

const lv = levelModel(JSON.parse(readFileSync(new URL("../../data/level_model.json", import.meta.url), "utf8")));
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);

const SEC = {label: "Security", common: false, proj_tag: "Security", proj: 2, xp_tag: "Security XP", xp: 20000};
const GROUP = {label: "Group", common: true, proj_tag: "Group", proj: 2};
const UNIX = {label: "Unix/Kernel", common: false, proj_tag: "Unix & Kernel", proj: 1, xp_tag: "Unix & Kernel", xp: 10000};
const tracks = [SEC, GROUP, UNIX];
const catalog = [
  {slug: "alpha", base_xp: 10000, hours: 100, tags: ["Security", "Security XP", "Group"]},
  {slug: "beta", base_xp: 5000, hours: 50, tags: ["Security"]},             // a Security project, not toward its XP
  {slug: "gamma", base_xp: 8000, hours: 80, tags: ["Security XP"]},         // Security XP only
  {slug: "delta", base_xp: 20000, hours: 200, tags: ["Unix & Kernel", "Group"]},
  {slug: "plain", base_xp: 3000, hours: 30, tags: []},
];
const bySlug = Object.fromEntries(catalog.map(c => [c.slug, c]));
const done = {alpha: 110, gamma: 100, "not-in-catalog": 100};
const ctx = {lv, bySlug, done, tracks, startLevel: 10, startMonth: "2027-01", deadline: "2027-06"};
const rows = [
  {id: "r1", slug: "beta", mark: 100, bonus: false, hours: 50, submitBy: "2027-05"},
  {id: "r2", slug: "delta", mark: 125, bonus: true, hours: 200, submitBy: "2027-03"},
  {id: "r3", slug: "alpha", mark: 125, bonus: false, hours: 60, submitBy: null},       // resubmission (done at 110)
  {id: "r4", slug: "plain", mark: 100, bonus: false, hours: 30, submitBy: "2027-08"},  // after the deadline
];

test("rel: how a project's GCC tags count toward a track", () => {
  assert.equal(rel(bySlug.alpha.tags, SEC), "full");
  assert.equal(rel(bySlug.beta.tags, SEC), "proj");
  assert.equal(rel(bySlug.gamma.tags, SEC), "xp");
  assert.equal(rel(bySlug.plain.tags, SEC), null);
  assert.equal(rel(bySlug.alpha.tags, GROUP), "full");     // no XP wall: a project is a full count
  assert.equal(rel(bySlug.delta.tags, UNIX), "full");      // same tag for projects and XP
  assert.equal(rel(undefined, SEC), null);
  assert.deepEqual(tracksOf(bySlug.delta.tags, tracks), [GROUP, UNIX]);
});

test("ruleOk needs both the project count and the XP wall", () => {
  assert.equal(ruleOk(SEC, {proj: 2, xp: 20000}), true);
  assert.equal(ruleOk(SEC, {proj: 2, xp: 19999}), false);
  assert.equal(ruleOk(SEC, {proj: 1, xp: 99999}), false);
  assert.equal(ruleOk(GROUP, {proj: 2, xp: 0}), true);
});

test("baseCoverage counts the validated catalog projects at their final mark", () => {
  const cov = baseCoverage(ctx);
  assert.deepEqual(cov.Security, {proj: 1, xp: 10000 * 1.1 + 8000});
  assert.deepEqual(cov.Group, {proj: 1, xp: 0});
  assert.deepEqual(cov["Unix/Kernel"], {proj: 0, xp: 0});
});

test("sequence: dated rows by month (ties keep table order), then the rest in table order", () => {
  const r = [
    {id: "a", submitBy: null}, {id: "b", submitBy: "2027-04"}, {id: "c", submitBy: "2027-02"},
    {id: "d", submitBy: "2027-04"}, {id: "e", submitBy: "bad"}, {id: "f", submitBy: "2027-02"},
  ];
  assert.deepEqual(sequence(r).map(x => x.id), ["c", "f", "b", "d", "a", "e"]);
});

test("simulate: levels add up in submit-month order, resubmissions pay the difference", () => {
  const R = simulate(ctx, rows);
  assert.deepEqual(R.steps.map(s => s.row.id), ["r2", "r1", "r4", "r3"]);
  assert.deepEqual(R.steps.map(s => s.k), [1, 2, 3, 4]);
  const xp = [20000 * 1.25 * 1.042, 5000, 3000, 10000 * 1.25 - 10000 * 1.1];
  R.steps.forEach((s, i) => near(s.xp, xp[i]));
  let total = 95000;                                                  // level 10
  const levels = xp.map(x => lv.levelAt(total += x));
  near(levels[0], 11 + (121050 - 105630) / (124446 - 105630));
  R.steps.forEach((s, i) => near(s.level, levels[i]));
  assert.equal(R.steps[0].prevLevel, 10);
  R.steps.slice(1).forEach((s, i) => assert.equal(s.prevLevel, R.steps[i].level));
  near(R.endLevel, 12 + (130550 - 124446) / (145782 - 124446));
  assert.deepEqual(R.steps.map(s => s.late), [false, false, true, false]);
  assert.deepEqual(R.steps.map(s => s.m), [ymNum("2027-03"), ymNum("2027-05"), ymNum("2027-08"), null]);
  assert.equal(R.totalHours, 340);
  assert.equal(R.nDated, 3);
  assert.equal(R.nUndated, 1);
  assert.equal(R.firstM, ymNum("2027-03"));
  assert.equal(R.lastM, ymNum("2027-08"));
  assert.equal(R.startM, ymNum("2027-01"));
  assert.equal(R.deadlineM, ymNum("2027-06"));
  assert.equal(R.byId.get("r3"), R.steps[3]);
});

test("simulate: coverage starts from what GCC counts; a resubmission adds XP but no project", () => {
  const R = simulate(ctx, rows);
  assert.equal(R.cov.Security.proj, 2);                                // alpha (validated) + beta
  near(R.cov.Security.xp, 19000 + 1500);                               // beta counts no XP, alpha's resubmission does
  assert.deepEqual(R.cov.Group, {proj: 2, xp: 0});                     // alpha (validated) + delta
  assert.equal(R.cov["Unix/Kernel"].proj, 1);
  near(R.cov["Unix/Kernel"].xp, 26050);
});

test("the Work Experience I example: 110 → 125 adds 6,300 XP and no second Work project", () => {
  const WORK = {label: "Work", common: true, proj_tag: "Work", proj: 2};
  const we = {slug: "work-experience-i", base_xp: 42000, hours: null, tags: ["Work"]};
  const c = {lv, bySlug: {[we.slug]: we}, done: {[we.slug]: 110}, tracks: [WORK], startLevel: 10, startMonth: "2027-01", deadline: null};
  const R = simulate(c, [{id: "w", slug: we.slug, mark: 125, bonus: false, hours: 0, submitBy: null}]);
  near(R.steps[0].xp, 6300);
  assert.deepEqual(R.cov.Work, {proj: 1, xp: 0});
  near(R.endLevel, lv.levelAt(95000 + 6300));
  assert.equal(R.steps[0].late, false);                                // no deadline: nothing is late
});

test("simulate ignores rows of unknown projects and handles an empty plan", () => {
  const R = simulate(ctx, [{id: "x", slug: "nope", mark: 100, bonus: false, hours: 10, submitBy: null}]);
  assert.equal(R.steps.length, 0);
  assert.equal(R.endLevel, 10);
  assert.equal(R.totalHours, 0);
  assert.equal(R.firstM, null);
});

test("pace: 'At your pace' and 'Pace needed'", () => {
  assert.equal(paceEstimateM("2027-01", 0, 10), ymNum("2027-01"));
  assert.equal(paceEstimateM("2027-01", 40, 10), ymNum("2027-01"));   // 4 weeks: Jan 29
  assert.equal(paceEstimateM("2027-01", 50, 10), ymNum("2027-02"));   // 5 weeks: Feb 5
  assert.equal(paceEstimateM("2027-01", 1, 0), ymNum("2027-03"));     // at least 0.1 h/week: 10 weeks, Mar 12
  const R = simulate(ctx, rows), ef = effortStats({startMonth: "2027-01", deadline: "2027-06", hoursPerWeek: 10}, R);
  near(ef.weeksAvail, 181 / 7, 0.01);                                  // Jan 1 → Jul 1 (a DST hour either way)
  near(ef.pace, 340 / (181 / 7), 0.01);
  assert.equal(ef.paceOk, false);
  assert.equal(ef.estM, ymNum("2027-08"));                              // 34 weeks from Jan 1
  assert.equal(ef.estOk, false);
  assert.equal(effortStats({startMonth: "2027-01", deadline: "2027-06", hoursPerWeek: 14}, R).paceOk, true);
  const none = effortStats({startMonth: "2027-01", deadline: null, hoursPerWeek: 10}, R);
  assert.equal(none.pace, null);
  assert.equal(none.estOk, null);
  assert.equal(none.estM, ymNum("2027-08"));
});

test("removeImpact: the end level and each track it counts toward, before → after", () => {
  const imp = removeImpact(ctx, rows, "r2");
  assert.equal(imp.row.id, "r2");
  near(imp.now.endLevel, simulate(ctx, rows).endLevel);
  near(imp.without.endLevel, simulate(ctx, rows.filter(r => r.id !== "r2")).endLevel);
  assert.deepEqual(imp.tracks.map(t => [t.tr.label, t.before.proj, t.after.proj, t.okBefore, t.okAfter]),
    [["Group", 2, 1, true, false], ["Unix/Kernel", 1, 0, true, false]]);
  assert.deepEqual(removeImpact(ctx, rows, "r4").tracks, []);
  assert.equal(removeImpact(ctx, rows, "missing"), null);
});

test("allMet: every track, the events, the level and a target at the title's level", () => {
  const title = {tracks, events: 5, level: 12};
  const R = simulate(ctx, rows);
  assert.equal(allMet(title, R, {events: 5, target: 12}), true);
  assert.equal(allMet(title, R, {events: 4, target: 12}), false);
  assert.equal(allMet(title, R, {events: 5, target: 11}), false);
  assert.equal(allMet(title, R, {events: 5, target: 12.5}), false);
  assert.equal(allMet(title, simulate(ctx, rows.slice(0, 1)), {events: 5, target: 12}), false);
});

test("standing: what a student already counts toward a title (wizard cards)", () => {
  const s = standing({lv, bySlug, done}, {tracks, level: 12}, 10.25);
  assert.deepEqual(s.tracks.map(t => [t.tr.label, t.cv.proj, t.ok]), [["Security", 1, false], ["Group", 1, false], ["Unix/Kernel", 0, false]]);
  near(s.tracks[0].cv.xp, 19000);
  assert.equal(s.level, 10.25);
  assert.equal(s.levelOk, false);
  assert.equal(standing({lv, bySlug, done}, {tracks, level: 10}, 10.25).levelOk, true);
});
