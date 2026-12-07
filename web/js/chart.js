// The level trajectory: calendar months on x, one dot per project at the submit month the student set, a
// shaded "not scheduled" lane on the right (hollow dots, dashed line, in table order), hover cards, click a
// dot to jump to its row, the History fold-out (validated projects as a grey line), and zoom.
//
// Zoom is semantic: a pinch (trackpad or touch) or ctrl/⌘ + scroll changes which months are shown and the
// chart is redrawn for that window, so text and dots stay sharp. Browsers report a trackpad pinch as a wheel
// event with ctrlKey set (Safari as gesture* events); preventDefault() keeps the page itself from zooming.
// Zoomed in: drag or swipe sideways to pan, double-click or "Reset zoom" to see everything. View only.
//
// app gives: S, R (simulate), eff(), tracks, history, ui, lv, bySlug, done, matches(row), jumpTo(row), render().

import {historyPoints} from "./levels.js";
import {rel, tracksOf, prevMark} from "./coverage.js";
import {$, esc, fmt, ymNum, mlabelM, dlabel, colOf, SHORT, GREY, chip, setHTML, showTip, hideTip} from "./util.js";

let app = null;
let ZOOM = null;          // [first month, last month] shown, or null = everything
let CH = null;            // geometry of the last drawing, for zoom and tooltips
const MINSPAN = 2;        // never closer than 2 months across

function viewWin(lo, hi) {
  if (!ZOOM) return [lo, hi];
  const span = Math.max(MINSPAN, Math.min(hi - lo, ZOOM[1] - ZOOM[0]));
  if (span >= hi - lo - 1e-6) { ZOOM = null; return [lo, hi]; }
  const a = Math.max(lo, Math.min(ZOOM[0], hi - span));
  return (ZOOM = [a, a + span]);
}
let frame = 0;
function zoomRender() {
  if (!frame) frame = requestAnimationFrame(() => { frame = 0; hideTip(); renderChart(app); });
}
function zoomAt(sx, factor) {          // sx: x in chart units; factor < 1 zooms in, > 1 out
  if (!CH) return;
  const {pl, calR} = CH, [vlo, vhi] = ZOOM || [CH.vlo, CH.vhi], span = vhi - vlo;   // ZOOM may be ahead of the last frame
  const a = vlo + (Math.max(pl, Math.min(calR, sx)) - pl) / (calR - pl) * span;   // the month under the fingers stays put
  const ns = Math.max(MINSPAN, span * factor), lo = a - (a - vlo) * ns / span;
  ZOOM = [lo, lo + ns];
  zoomRender();
}
function panBy(dm) { if (ZOOM) { ZOOM = [ZOOM[0] + dm, ZOOM[1] + dm]; zoomRender(); } }

const firstColor = slug => { const t = tracksOf((app.bySlug[slug] || {}).tags, app.tracks)[0]; return t ? colOf(t.label) : GREY; };

export function renderChart(a) {
  app = a;
  const {S, R} = app, e = app.eff(), el = $("chart");
  const W = Math.max(560, Math.round(el.clientWidth || 1000)), H = W < 800 ? 300 : 340, pl = 40, pr = 22, pt = 28, pb = 50;
  const dl = R.deadlineM, plotW = W - pl - pr;
  const dSteps = R.steps.filter(s => s.m != null), uSteps = R.steps.filter(s => s.m == null);   // steps: dated by month, then undated
  const hist = app.ui.showHistory ? historyPoints(app.history, e.startLevel, app.lv) : [];
  // calendar on the left (history? → start → max(last submit, deadline)), the "not scheduled" lane on the right
  const loM = hist.length ? Math.floor(Math.min(hist[0].m, R.startM)) : R.startM;
  const hiM = Math.max(R.lastM ?? R.startM, dl ?? R.startM + 5, R.startM) + 1;
  const bandW = uSteps.length ? (dSteps.length || hist.length ? Math.min(0.4, 0.13 + 0.02 * uSteps.length) : 0.5) * plotW : 0;
  const gap = uSteps.length ? 16 : 0, calR = W - pr - bandW - gap;
  const [vlo, vhi] = viewWin(loM, hiM);
  CH = {W, pl, calR, vlo, vhi, hist};
  const X = m => pl + (calR - pl) * ((m - vlo) / ((vhi - vlo) || 1));
  const inView = x => x >= pl - 0.5 && x <= calR + 0.5;
  const perM = {};
  dSteps.forEach(s => (perM[s.m] = perM[s.m] || []).push(s));
  const mpos = s => { const g = perM[s.m], k = g.indexOf(s), n = g.length; return Math.max(R.startM, s.m) + (n === 1 ? 0.5 : 0.15 + 0.7 * k / (n - 1)); };
  const pts = [{x: X(R.startM), lv: e.startLevel, step: null}]
    .concat(dSteps.map(s => ({x: X(mpos(s)), lv: s.level, step: s})))
    .concat(uSteps.map((s, k) => ({x: calR + gap + bandW * (k + 0.5) / uSteps.length, lv: s.level, step: s, und: true})));
  const hpts = hist.map(p => Object.assign(p, {x: X(p.m)}));
  // the level axis fits what's on screen (zoomed: only the dots in the window, plus the target)
  const vis = p => p.und || inView(p.x);
  let lvs;
  if (ZOOM) {   // the dots inside the window, plus the nearest one on each side so the line through it fits too
    const line = hpts.concat(pts.filter(p => !p.und)).sort((a, b) => a.x - b.x);
    const i0 = line.findIndex(p => p.x >= pl - 0.5), i1 = line.findLastIndex(p => p.x <= calR + 0.5);
    lvs = line.slice(Math.max(0, (i0 < 0 ? line.length : i0) - 1), (i1 < 0 ? 0 : i1) + 2).map(p => p.lv)
      .concat(pts.filter(p => p.und).map(p => p.lv), [S.target]);
  } else lvs = pts.map(p => p.lv).concat([S.target, e.startLevel], hpts.map(p => p.lv), hpts.length ? [0] : []);
  const lo = Math.floor(Math.min(...lvs)), hi = Math.ceil(Math.max(...lvs) + 0.25);
  const Y = lv => pt + (H - pt - pb) * (1 - (lv - lo) / ((hi - lo) || 1));
  const ystep = hi - lo > 12 ? 2 : 1;
  let grid = "";
  for (let l = lo; l <= hi; l += ystep) grid += `<line x1="${pl}" y1="${Y(l)}" x2="${W - pr}" y2="${Y(l)}" stroke="#18202a"/><text x="${pl - 6}" y="${Y(l) + 3}" text-anchor="end">${l}</text>`;
  let vgrid = "";
  const step = Math.max(1, Math.ceil((vhi - vlo) / Math.max(2, Math.floor((calR - pl) / 56))));
  for (let m = Math.ceil(vlo / step) * step; m < vhi; m += step) {
    const x = X(m);
    vgrid += `<line x1="${x}" y1="${pt}" x2="${x}" y2="${H - pb}" stroke="#141b24"/><text x="${x}" y="${H - pb + 16}" text-anchor="middle" transform="rotate(30 ${x} ${H - pb + 16})">${mlabelM(m)}</text>`;
  }
  let band = "";
  if (uSteps.length) {
    const bx = calR + gap / 2;
    band = `<rect x="${bx}" y="${pt}" width="${W - pr - bx}" height="${H - pt - pb}" fill="#8b949e" opacity=".05"/>`
      + `<line x1="${bx}" y1="${pt}" x2="${bx}" y2="${H - pb}" stroke="#39414d" stroke-dasharray="3 3"/>`
      + `<text x="${bx + 6}" y="${pt - 9}" fill="#9aa7b4">not scheduled · ${uSteps.length}</text>`
      + `<text x="${(bx + W - pr) / 2}" y="${H - pb + 16}" text-anchor="middle">no submit month yet</text>`;
  }
  let past = "";
  if (hpts.length) {
    const nx = X(R.startM);
    past = `<rect x="${pl}" y="${pt}" width="${Math.max(0, Math.min(nx, calR) - pl)}" height="${H - pt - pb}" fill="#ffffff" opacity=".018"/>`
      + `<line x1="${nx}" y1="${pt}" x2="${nx}" y2="${H - pb}" stroke="#6e7681" stroke-dasharray="2 3"/>`
      + `<text x="${nx + 4}" y="${pt - 9}" fill="#9aa7b4">now</text>`
      + (nx > pl + 90 ? `<text x="${pl + 4}" y="${pt - 9}" fill="#6e7681">validated · ${hpts.length}</text>` : "")
      + `<path d="M${X(hpts[0].m).toFixed(1)},${Y(0).toFixed(1)} ` + hpts.map(p => `L${p.x.toFixed(1)},${Y(p.lv).toFixed(1)}`).join(" ")
      + ` L${nx.toFixed(1)},${Y(e.startLevel).toFixed(1)}" fill="none" stroke="#6e7681" stroke-width="1.6"/>`;
  }
  const P = p => `${p.x.toFixed(1)},${Y(p.lv).toFixed(1)}`;
  const cal = pts.filter(p => !p.und), und = pts.filter(p => p.und), lastCal = cal[cal.length - 1];
  const solid = cal.map((p, i) => (i ? "L" : "M") + P(p)).join(" ");
  // zoomed so the last dated dot is off screen: the dashed tail starts at the window's right edge, at that dot's level
  const tail = inView(lastCal.x) ? P(lastCal) : `${calR.toFixed(1)},${Y(lastCal.lv).toFixed(1)}`;
  const dashed = und.length ? "M" + tail + " " + und.map(p => "L" + P(p)).join(" ") : "";
  const area = cal.length > 1 ? `M${cal[0].x.toFixed(1)},${Y(lo)} ` + cal.map(p => "L" + P(p)).join(" ") + ` L${lastCal.x.toFixed(1)},${Y(lo)} Z` : "";
  const tgtY = Y(S.target);
  // value labels, placed greedily (now, last, first, plan, then history); one that would overlap a dot or another label is skipped
  const boxes = pts.concat(hpts).filter(vis).map(p => ({x0: p.x - 5, x1: p.x + 5, y0: Y(p.lv) - 5, y1: Y(p.lv) + 5}));
  boxes.push({x0: W - pr - 62, x1: W - pr, y0: tgtY - 16, y1: tgtY - 2});
  const free = b => !boxes.some(o => b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 && b.y1 > o.y0);
  const place = p => {
    if (!vis(p)) return false;
    const y = Y(p.lv) - 11, b = {x0: p.x - 16, x1: p.x + 16, y0: y - 9, y1: y + 3};
    if (free(b)) { boxes.push(b); return true; }
    return false;
  };
  const last = pts.length - 1, shown = new Set();
  [0, last].concat(pts.map((_, i) => i).filter(i => i && i !== last)).forEach(i => { if (place(pts[i])) shown.add(i); });
  const hshown = new Set();
  hpts.forEach((p, i) => { if (p.xp > 0 && place(p)) hshown.add(i); });
  const filtering = app.ui.filters.length > 0;
  const nodeSVG = (p, i) => {
    const row = p.step && p.step.row, col = row ? firstColor(row.slug) : "#c9d1d9";
    const dim = row && filtering && !app.matches(row);
    const x = p.x.toFixed(1), y = Y(p.lv).toFixed(1);
    return `<g class="node${dim ? " dim" : ""}" data-node="${i}">`
      + (row && row.bonus ? `<circle cx="${x}" cy="${y}" r="7" fill="none" stroke="#e3b341" stroke-width="1.8"/>` : "")
      + (p.und ? `<circle cx="${x}" cy="${y}" r="4" fill="#090c12" stroke="${col}" stroke-width="2"/>` : `<circle cx="${x}" cy="${y}" r="4" fill="${col}"/>`)
      + (shown.has(i) ? `<text x="${x}" y="${(Y(p.lv) - 11).toFixed(1)}" text-anchor="middle" fill="${col}">${p.lv.toFixed(2)}</text>` : "")
      + `<circle cx="${x}" cy="${y}" r="12" fill="transparent"/></g>`;
  };
  const calNodes = pts.map((p, i) => p.und ? "" : nodeSVG(p, i)).join(""), undNodes = pts.map((p, i) => p.und ? nodeSVG(p, i) : "").join("");
  const hnodes = hpts.map((p, i) => {
    const col = p.h.core === "outer" ? firstColor(p.h.slug) : "#6e7681", x = p.x.toFixed(1), y = Y(p.lv).toFixed(1);
    return `<g class="node" data-hist="${i}"><circle cx="${x}" cy="${y}" r="${p.xp > 0 ? 3.4 : 2.4}" fill="${col}" stroke="#090c12" stroke-width="1"/>`
      + (hshown.has(i) ? `<text x="${x}" y="${(Y(p.lv) - 11).toFixed(1)}" text-anchor="middle" fill="#6e7681">${p.lv.toFixed(1)}</text>` : "")
      + `<circle cx="${x}" cy="${y}" r="9" fill="transparent"/></g>`;
  }).join("");
  const deadline = dl == null ? "" : (() => {
    const dlX = X(dl + 1);   // the deadline month is usable to its end
    return `<line x1="${dlX}" y1="${pt}" x2="${dlX}" y2="${H - pb}" stroke="#ff6b6b" stroke-dasharray="4 4" opacity=".8"/>`
      + `<text x="${dlX - 4}" y="${pt - 9}" text-anchor="end" fill="#ff6b6b">deadline ${mlabelM(dl)}</text>`;
  })();
  el.innerHTML =
    `<svg viewBox="0 0 ${W} ${H}" width="100%">
      <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6aa8ff"/><stop offset="1" stop-color="#6aa8ff" stop-opacity="0"/></linearGradient>
      <clipPath id="calclip"><rect x="${pl - 9}" y="0" width="${calR - pl + 18}" height="${H}"/></clipPath></defs>
      ${grid}${band}
      <g clip-path="url(#calclip)">${vgrid}${past}
      ${area ? `<path d="${area}" fill="url(#g)" opacity="0.14"/>` : ""}
      ${deadline}
      </g>
      <line x1="${pl}" y1="${tgtY}" x2="${W - pr}" y2="${tgtY}" stroke="#3fb950" stroke-dasharray="5 4"/>
      <text x="${W - pr}" y="${tgtY - 5}" text-anchor="end" fill="#3fb950">target ${esc(S.target)}</text>
      <g clip-path="url(#calclip)"><path d="${solid}" fill="none" stroke="#6aa8ff" stroke-width="2"/>${hnodes}</g>
      ${dashed ? `<path d="${dashed}" fill="none" stroke="#6aa8ff" stroke-width="1.6" stroke-dasharray="5 4" opacity=".7"/>` : ""}
      <g clip-path="url(#calclip)">${calNodes}</g>${undNodes}
    </svg>`;
  $("zoomReset").hidden = !ZOOM;
  el.classList.toggle("zoomed", !!ZOOM);
  $("histBtn").classList.toggle("on", !!app.ui.showHistory);
  $("histLbl").textContent = app.ui.showHistory ? "Hide history" : `History · ${app.history.length}`;
  setHTML($("legend"), app.tracks.map(t => `<span><i data-c="${colOf(t.label)}"></i>${esc(SHORT(t.label))}</span>`).join("")
    + `<span><i class="ring"></i>coalition bonus</span><span><i class="hollow"></i>no submit month yet</span>`
    + (app.ui.showHistory ? `<span><i class="hist"></i>validated (levels approximate)</span>` : "")
    + `<span class="hint">hover a dot for details · click to jump to its row · pinch or ctrl/⌘-scroll to zoom${ZOOM ? " · drag to pan · double-click to reset" : ""}</span>`);
}

// ---------- hover cards ----------
function nodeTip(i) {
  const e = app.eff();
  if (i === 0) return `<div class="tt-h">Today</div><div>Level <b>${e.startLevel.toFixed(2)}</b> · ${mlabelM(ymNum(e.startMonth))}</div>`;
  const s = app.R.steps[i - 1];
  if (!s) return "";
  const row = s.row, c = app.bySlug[row.slug], tr = tracksOf(c.tags, app.tracks), prev = prevMark(app.done, row.slug);
  return `<div class="tt-h tcol" data-c="${tr[0] ? colOf(tr[0].label) : "#e9eef5"}">${esc(c.name)}</div>`
    + `<span class="tt-b ${row.bonus ? "on" : ""}">${row.bonus ? "★ Coalition bonus ON (+4.2%)" : "No coalition bonus"}</span>`
    + (s.m != null
      ? `<div>Submit by <b>${mlabelM(s.m)}</b>${s.late ? ' — <span class="bad">after the deadline</span>' : ""}</div>`
      : `<div class="warn">No submit month yet — set one in the plan</div>`)
    + `<div>Level <b>${s.prevLevel.toFixed(2)} → ${s.level.toFixed(2)}</b> (+${(s.level - s.prevLevel).toFixed(2)})</div>`
    + (prev != null
      ? `<div>Resubmission <b>${prev} → ${esc(row.mark)}</b>: +${fmt(s.xp)} XP (only the difference) · ~${esc(row.hours)}h</div>`
      : `<div>+${fmt(s.xp)} XP · mark ${esc(row.mark)} · ~${esc(row.hours)}h</div>`)
    + (tr.length ? `<div class="mt4">${tr.map(t => chip(t, rel(c.tags, t))).join("")}</div>` : "");
}
function histTip(i) {
  const p = CH && CH.hist[i];
  if (!p) return "";
  const h = p.h, c = app.bySlug[h.slug], tr = c ? tracksOf(c.tags, app.tracks) : [];
  return `<div class="tt-h">${esc(h.name)}</div>`
    + `<span class="tt-b">${h.core === "outer" ? "Outer core" : "Common Core"} · validated</span>`
    + `<div>${esc(dlabel(h.date))} · mark <b>${esc(h.mark)}</b></div>`
    + `<div>${p.xp > 0 ? `+${fmt(p.xp)} XP · level ≈ ${p.prev.toFixed(2)} → ${p.lv.toFixed(2)}` : "no XP of its own (part of a module set or an exam)"}</div>`
    + (tr.length ? `<div class="mt4">${tr.map(t => chip(t, rel(c.tags, t))).join("")}</div>` : "")
    + `<div class="meta mt4">past levels are approximate: 42 has re-weighted some projects since</div>`;
}

// ---------- wiring (once) ----------
export function initChart(a) {
  app = a;
  const el = $("chart");
  const toSvg = cx => { const r = el.getBoundingClientRect(); return (cx - r.left) * (CH ? CH.W : r.width) / (r.width || 1); };
  const monthsPerPx = () => { const r = el.getBoundingClientRect(); return CH ? (CH.vhi - CH.vlo) / (CH.calR - CH.pl) * CH.W / (r.width || 1) : 0; };
  let gesture = null;
  el.addEventListener("wheel", e => {
    if (e.ctrlKey || e.metaKey) {                     // trackpad pinch (Chrome, Firefox, Edge) or ctrl/⌘ + mouse wheel
      e.preventDefault();
      if (gesture) return;
      const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
      zoomAt(toSvg(e.clientX), Math.exp(Math.max(-60, Math.min(60, dy)) * 0.01));
      return;
    }
    if (!ZOOM) return;                                 // not zoomed: scrolling stays the page's
    const dx = e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX;
    if (Math.abs(dx) > Math.abs(e.deltaY) || e.shiftKey) { e.preventDefault(); panBy(dx * monthsPerPx()); }
  }, {passive: false});
  // Safari's trackpad pinch
  el.addEventListener("gesturestart", e => { e.preventDefault(); gesture = {scale: 1, x: toSvg(e.clientX ?? 0)}; });
  el.addEventListener("gesturechange", e => { e.preventDefault(); if (!gesture) return; zoomAt(gesture.x, gesture.scale / e.scale); gesture.scale = e.scale; });
  el.addEventListener("gestureend", e => { e.preventDefault(); gesture = null; });
  // drag to pan, two fingers to pinch (touch screens)
  const ptrs = new Map();
  let drag = null, pinch = null, suppressClick = false;
  el.addEventListener("pointerdown", e => {
    if (e.button) return;
    ptrs.set(e.pointerId, e.clientX);
    if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = {d: Math.max(10, Math.abs(a - b)), x: toSvg((a + b) / 2)}; drag = null; }
    else if (ptrs.size === 1 && ZOOM && CH) drag = {x: e.clientX, lo: CH.vlo, span: CH.vhi - CH.vlo, k: monthsPerPx(), moved: false};
  });
  addEventListener("pointermove", e => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, e.clientX);
    if (pinch && ptrs.size === 2) { const [a, b] = [...ptrs.values()], d = Math.max(10, Math.abs(a - b)); zoomAt(pinch.x, pinch.d / d); pinch.d = d; }
    else if (drag) {
      const dx = e.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) > 4) { drag.moved = true; el.classList.add("panning"); hideTip(); }
      if (drag.moved) { const lo = drag.lo - dx * drag.k; ZOOM = [lo, lo + drag.span]; zoomRender(); }
    }
  });
  const up = e => {
    ptrs.delete(e.pointerId);
    if (ptrs.size < 2) pinch = null;
    if (drag) { if (drag.moved) suppressClick = true; drag = null; el.classList.remove("panning"); }
  };
  addEventListener("pointerup", up);
  addEventListener("pointercancel", up);
  el.addEventListener("click", e => {
    if (suppressClick) { suppressClick = false; return; }   // a drag isn't a click on a dot
    const n = e.target.closest("[data-node]");
    const s = n && app.R.steps[+n.dataset.node - 1];
    if (s) app.jumpTo(s.row);
  });
  el.addEventListener("dblclick", () => { if (ZOOM) { ZOOM = null; zoomRender(); } });
  // hover cards
  el.addEventListener("mouseover", e => {
    const n = e.target.closest("[data-node]");
    if (n) { showTip(nodeTip(+n.dataset.node), n.getBoundingClientRect()); return; }
    const h = e.target.closest("[data-hist]");
    if (h) showTip(histTip(+h.dataset.hist), h.getBoundingClientRect());
  });
  el.addEventListener("mouseout", e => {
    const from = e.target.closest("[data-node],[data-hist]");
    if (from && !from.contains(e.relatedTarget)) hideTip();
  });
  $("zoomReset").addEventListener("click", () => { ZOOM = null; hideTip(); renderChart(app); });
  $("histBtn").addEventListener("click", () => { app.ui.showHistory = !app.ui.showHistory; hideTip(); app.render(); });
  let resize;
  addEventListener("resize", () => { clearTimeout(resize); resize = setTimeout(() => { if (app.R && !$("app").hidden) renderChart(app); }, 120); });
}
