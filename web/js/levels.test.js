// node --test 'web/js/*.test.js': the level maths, pinned to 42calculator.fr's formula and data/level_model.json.

import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {xpAt, levelAt, earned, gain, defaultHours, levelModel, historyPoints, MAX_MARK, COALITION} from "./levels.js";

const model = JSON.parse(readFileSync(new URL("../../data/level_model.json", import.meta.url), "utf8"));
const L = model.levels;
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);

test("the level table is the one the formulas expect", () => {
  assert.equal(L.length, 31);
  L.forEach(([lvl], i) => assert.equal(lvl, i));
  assert.equal(model.coalition_bonus_factor, COALITION);
  assert.equal(MAX_MARK, 125);
});

test("xpAt interpolates linearly between whole levels", () => {
  assert.equal(xpAt(L, 0), 0);
  assert.equal(xpAt(L, 10), 95000);
  assert.equal(xpAt(L, 10.5), 100315);            // 95000 + (105630 − 95000) / 2
  near(xpAt(L, 7.25), 63559 + (74340 - 63559) * 0.25);
  assert.equal(xpAt(L, 21), 457632);
  assert.equal(xpAt(L, 30), 1484070);              // last level: the table's end
  assert.equal(xpAt(L, 30.5), 1484070);
  assert.equal(xpAt(L, -1), 0);
});

test("levelAt is the inverse, floored at 0 and capped at the last level", () => {
  assert.equal(levelAt(L, 0), 0);
  assert.equal(levelAt(L, -500), 0);
  assert.equal(levelAt(L, 462), 1);
  assert.equal(levelAt(L, 100315), 10.5);
  near(levelAt(L, 121050), 11 + 15420 / 18816);
  assert.equal(levelAt(L, 2e6), 30);
  for (const lvl of [0.5, 4.2, 7.25, 12.75, 20.99, 29.5]) near(levelAt(L, xpAt(L, lvl)), lvl);
});

test("earned = base × mark/100, × 1.042 with the coalition bonus", () => {
  assert.equal(earned(9450, 100, false), 9450);
  assert.equal(earned(9450, 125, false), 11812.5);
  near(earned(9450, 125, true), 12308.625);
  near(earned(42000, 110, false), 46200);
  near(earned(10000, 100, true, 1.1), 11000);      // the factor comes from the model
  assert.equal(earned(null, 100, false), 0);
});

test("a resubmission pays only the XP above the old mark", () => {
  // Work Experience I (base 42,000) validated at 110, resubmitted at 125: +6,300 XP, not 52,500
  near(gain(42000, 125, false, 110), 6300);
  near(gain(42000, 125, true, 110), 52500 * 1.042 - 46200);   // the old submission is assumed without coalition
  assert.equal(gain(42000, 110, false, 110), 0);
  assert.equal(gain(42000, 100, false, 110), 0);                // never negative
  assert.equal(gain(42000, 125, false), 52500);                 // not done before: the full amount
  assert.equal(gain(42000, "", false), 0);                      // an empty mark counts as 0
});

test("default hours are the nominal hours times the pace factor, rounded", () => {
  assert.equal(defaultHours({hours: 98}), 98);
  assert.equal(defaultHours({hours: 98}, 0.5), 49);
  assert.equal(defaultHours({hours: 75}, 0.6), 45);
  assert.equal(defaultHours({hours: 10}, 1.25), 13);
  assert.equal(defaultHours({hours: null}, 2), 0);
});

test("levelModel binds the table and the coalition factor", () => {
  const lv = levelModel(model);
  assert.equal(lv.factor, 1.042);
  assert.equal(lv.xpAt(10.5), 100315);
  assert.equal(lv.levelAt(100315), 10.5);
  near(lv.earned(9450, 125, true), 12308.625);
  near(lv.gain(42000, 125, false, 110), 6300);
});

test("history points are date-ordered and scaled to land on the current level", () => {
  const lv = levelModel(model);
  const history = [
    {slug: "b", name: "B", date: "2024-03-10", base_xp: 1000, mark: 100, core: "common"},
    {slug: "a", name: "A", date: "2023-11-02", base_xp: 3000, mark: 100, core: "common"},
    {slug: "c", name: "C", date: "2024-01-15", base_xp: null, mark: 100, core: "common"},
  ];
  const pts = historyPoints(history, 6.5, lv);
  assert.deepEqual(pts.map(p => p.h.slug), ["a", "c", "b"]);
  assert.deepEqual(pts.map(p => p.xp), [3000, 0, 1000]);
  const k = xpAt(L, 6.5) / 4000;
  near(pts[0].lv, levelAt(L, 3000 * k));
  assert.equal(pts[1].lv, pts[0].lv);           // no known XP: no step
  assert.equal(pts[1].prev, pts[0].lv);
  near(pts[2].lv, 6.5);                 // ends exactly on the current level
  near(pts[2].m, 2024 * 12 + 2 + 9 / 31);
  assert.equal(pts[0].prev, 0);
  assert.deepEqual(historyPoints([], 6.5, lv), []);
});
