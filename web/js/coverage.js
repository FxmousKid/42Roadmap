// RNCP coverage and the plan model: how projects count toward a title's rules, what the student already
// counts, the level path of a plan, effort stats and the impact of removing a row. Pure: no DOM.
//
// A "context" (ctx) holds what every computation needs:
//   {lv, bySlug, done, tracks, startLevel, startMonth, deadline}
// lv is levelModel(...) from levels.js, bySlug maps catalog slugs to projects, done maps validated slugs to
// their final mark, tracks are the chosen title's rules (data/rncp.json), months are "YYYY-MM" (deadline may be null).

import {YM, ymNum, ymStr, addWeeks, monthStart} from "./util.js";

/** How a project with these GCC tags counts toward a track: "full" (a project and its XP), "xp" (XP total
 *  only), "proj" (project count only) or null. */
export function rel(tags, tr) {
  const t = tags || [];
  const p = t.includes(tr.proj_tag), x = tr.xp_tag ? t.includes(tr.xp_tag) : false;
  return p ? (tr.xp_tag && !x ? "proj" : "full") : (x ? "xp" : null);
}
export const tracksOf = (tags, tracks) => tracks.filter(tr => rel(tags, tr));
export const ruleOk = (tr, cv) => cv.proj >= tr.proj && (tr.xp == null || cv.xp >= tr.xp);
export const prevMark = (done, slug) => Object.hasOwn(done, slug) ? Number(done[slug]) : null;
/** Dates are never guessed: a row has a submit month only if the student set one. */
export const dated = row => YM.test(row.submitBy || "");

/** What GCC already counts: the validated catalog projects with their GCC tags, at their final mark. */
export function baseCoverage({lv, bySlug, done, tracks}) {
  const cov = {};
  tracks.forEach(tr => { cov[tr.label] = {proj: 0, xp: 0}; });
  Object.entries(done).forEach(([slug, mark]) => {
    const c = bySlug[slug];
    if (!c) return;
    const e = lv.earned(c.base_xp, Number(mark), false);
    tracks.forEach(tr => {
      const r = rel(c.tags, tr);
      if (!r) return;
      if (r !== "xp") cov[tr.label].proj++;
      if (r !== "proj" && tr.xp_tag) cov[tr.label].xp += e;
    });
  });
  return cov;
}

/** Rows with a submit month first, earliest first (same month keeps table order), then the rest in table order. */
export function sequence(rows) {
  return rows.filter(dated).sort((a, b) => ymNum(a.submitBy) - ymNum(b.submitBy)).concat(rows.filter(r => !dated(r)));
}

/**
 * One pass over the plan. Levels add up in submit-month order. A resubmission pays only the XP above the old
 * mark and adds no project to any count (GCC already counts it). Returns the end level, total hours, the
 * coverage per track and one step per row: {row, xp, level, prevLevel, m, late, k}.
 */
export function simulate(ctx, rows) {
  const {lv, bySlug, done, tracks, startLevel, startMonth, deadline} = ctx;
  const startM = ymNum(startMonth), dl = deadline ? ymNum(deadline) : null;
  const cov = baseCoverage(ctx);
  let xp = lv.xpAt(startLevel), hours = 0, prevLevel = startLevel, firstM = null, lastM = null, nDated = 0;
  const steps = sequence(rows.filter(r => bySlug[r.slug])).map((row, k) => {
    const c = bySlug[row.slug], prev = prevMark(done, row.slug);
    const e = lv.gain(c.base_xp, row.mark, row.bonus, prev);
    xp += e;
    hours += Number(row.hours) || 0;
    const m = dated(row) ? ymNum(row.submitBy) : null;
    if (m != null) {
      nDated++;
      if (firstM == null || m < firstM) firstM = m;
      if (lastM == null || m > lastM) lastM = m;
    }
    tracks.forEach(tr => {
      const r = rel(c.tags, tr);
      if (!r) return;
      if (r !== "xp" && prev == null) cov[tr.label].proj++;
      if (r !== "proj" && tr.xp_tag) cov[tr.label].xp += e;
    });
    const level = lv.levelAt(xp), step = {row, xp: e, level, prevLevel, m, late: m != null && dl != null && m > dl, k: k + 1};
    prevLevel = level;
    return step;
  });
  return {
    endLevel: lv.levelAt(xp), totalHours: hours, startM, deadlineM: dl, firstM, lastM, nDated,
    nUndated: steps.length - nDated, cov, steps, byId: new Map(steps.map(s => [s.row.id, s])),
  };
}

/** ≈ the month you'd finish working through hoursTotal back to back at hoursPerWeek. A stat, never a plan date. */
export function paceEstimateM(startMonth, totalHours, hoursPerWeek) {
  return ymNum(ymStr(addWeeks(startMonth, totalHours / Math.max(hoursPerWeek, 0.1))));
}

/** Effort stats: "At your pace" (estM) and, with a deadline, "Pace needed" (h/week to fit before it). */
export function effortStats({startMonth, deadline, hoursPerWeek}, sim) {
  const estM = paceEstimateM(startMonth, sim.totalHours, hoursPerWeek);
  if (!deadline) return {estM, weeksAvail: null, pace: null, paceOk: null, estOk: null};
  const dl = ymNum(deadline);   // the deadline month is usable to its end
  const weeksAvail = Math.max(0.1, (monthStart(dl + 1) - monthStart(sim.startM)) / 6048e5);
  const pace = sim.totalHours / weeksAvail;
  return {estM, weeksAvail, pace, paceOk: pace <= hoursPerWeek + 1e-9, estOk: estM <= dl};
}

/** What removing one row would change: end level, and for each track it counts toward, before → after. */
export function removeImpact(ctx, rows, id) {
  const row = rows.find(r => r.id === id);
  if (!row) return null;
  const now = simulate(ctx, rows), without = simulate(ctx, rows.filter(r => r.id !== id));
  const tags = (ctx.bySlug[row.slug] || {}).tags;
  const tracks = tracksOf(tags, ctx.tracks).map(tr => {
    const before = now.cov[tr.label], after = without.cov[tr.label];
    return {tr, before, after, okBefore: ruleOk(tr, before), okAfter: ruleOk(tr, after)};
  });
  return {row, now, without, tracks};
}

/** Every rule of the title met: tracks, events, level (and a target at least the title's level). */
export function allMet(title, sim, {events, target}) {
  return title.tracks.every(tr => ruleOk(tr, sim.cov[tr.label])) && events >= title.events
    && sim.endLevel >= target && target >= title.level;
}

/** Where the student stands on a title today (wizard cards): coverage per track and level against the title's. */
export function standing({lv, bySlug, done}, title, level) {
  const cov = baseCoverage({lv, bySlug, done, tracks: title.tracks});
  return {
    tracks: title.tracks.map(tr => ({tr, cv: cov[tr.label], ok: ruleOk(tr, cov[tr.label])})),
    level, levelOk: level >= title.level,
  };
}
