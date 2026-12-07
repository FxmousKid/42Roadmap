// Level maths, the way 42calculator.fr does it (docs/level-model.md). Pure: no DOM, no state.
//
//   earned   = base_xp × (mark / 100) × (coalition ? 1.042 : 1)
//   level    = linear interpolation over the cumulative level → XP table (data/level_model.json)
//   resubmit = earned(new mark) − earned(old mark), never below 0; the old submission is assumed without coalition

export const MAX_MARK = 125;
export const COALITION = 1.042;

/** Cumulative XP at a (fractional) level. The table is [[level, xp], ...] indexed by whole level. */
export function xpAt(levels, L) {
  const r = Math.floor(L), a = levels[r], b = levels[r + 1];
  if (!a) return 0;
  if (!b) return a[1];
  return a[1] + (b[1] - a[1]) * (L - r);
}

/** Level reached with a cumulative XP total (capped at the table's last level). */
export function levelAt(levels, xp) {
  if (xp <= 0) return 0;
  for (let i = 0; i < levels.length - 1; i++) {
    const x0 = levels[i][1], x1 = levels[i + 1][1];
    if (xp < x1) return levels[i][0] + (xp - x0) / (x1 - x0);
  }
  return levels[levels.length - 1][0];
}

/** XP a validated project pays. */
export function earned(base, mark, coalition, factor = COALITION) {
  return base * (mark / 100) * (coalition ? factor : 1);
}

/** XP a plan row adds: the full amount, or for a resubmission only what lies above the old mark. */
export function gain(base, mark, coalition, prevMark = null, factor = COALITION) {
  const full = earned(base, Number(mark) || 0, coalition, factor);
  return prevMark == null ? full : Math.max(0, full - earned(base, prevMark, false, factor));
}

/** A project's hours for a new row: its nominal hours times the student's pace factor. */
export function defaultHours(project, paceFactor = 1) {
  return project.hours == null ? 0 : Math.round(project.hours * paceFactor);
}

/** The functions above bound to one level model (data/level_model.json). */
export function levelModel(model) {
  const levels = model.levels, factor = model.coalition_bonus_factor ?? COALITION;
  return {
    levels, factor,
    xpAt: L => xpAt(levels, L),
    levelAt: xp => levelAt(levels, xp),
    earned: (base, mark, coalition) => earned(base, mark, coalition, factor),
    gain: (base, mark, coalition, prevMark) => gain(base, mark, coalition, prevMark, factor),
  };
}

/**
 * The History line: validated projects ({slug, name, date, base_xp, mark, core}) in date order, each with the
 * level reached. 42 has re-weighted some projects since, so past XP is scaled to land exactly on the current
 * level: the shape is real, the in-between levels approximate. A project with no known base XP adds no step.
 * m is a fractional month number (day 1 = the month's start).
 */
export function historyPoints(history, startLevel, lv) {
  const hist = history.slice().sort((a, b) => a.date < b.date ? -1 : a.date > b.date ? 1 : 0);
  const raw = hist.map(h => lv.earned(Number(h.base_xp) || 0, Number(h.mark) || 0, false));
  const sum = raw.reduce((a, b) => a + b, 0), k = sum > 0 ? lv.xpAt(startLevel) / sum : 1;
  let acc = 0;
  return hist.map((h, i) => {
    const prev = lv.levelAt(acc);
    acc += raw[i] * k;
    const [y, m, d] = h.date.split("-").map(Number);
    return {h, m: y * 12 + (m - 1) + (d - 1) / 31, lv: lv.levelAt(acc), prev, xp: raw[i]};
  });
}
