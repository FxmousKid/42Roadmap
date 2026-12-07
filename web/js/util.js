// Small shared helpers: months, formatting, track colours, and a few DOM utilities.
// Nothing here touches the DOM at import time, so the pure modules (and their node tests) can import it.

export const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const YM = /^\d{4}-\d{2}$/;   // a month, as <input type="month"> gives it

// ---------- months ----------
// A month number m = year × 12 + (month − 1), so months add and compare like integers.
export function ymNum(ym) { const [y, m] = String(ym).split("-").map(Number); return y * 12 + (m - 1); }
export function ymStr(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0"); }
export function monthStart(m) { return new Date(Math.floor(m / 12), ((m % 12) + 12) % 12, 1); }
export function addWeeks(ym, weeks) {
  const [y, m] = ym.split("-").map(Number), d = new Date(y, m - 1, 1);
  d.setDate(d.getDate() + Math.round(weeks * 7));
  return d;
}
export const currentMonth = () => ymStr(new Date());
export function mlabelM(m) { m = Math.floor(m); return MON[((m % 12) + 12) % 12] + " '" + String(Math.floor(m / 12)).slice(-2); }
export function dlabel(iso) { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MON[m - 1]} ${y}`; }
/** "7 Dec 2026, 14:03" in local time, from an ISO timestamp (falls back to the raw text). */
export function fmtWhen(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d)) return String(iso || "").replace("T", " ").slice(0, 16);
  return `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}, ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

// ---------- text ----------
export function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
export const fmt = n => Math.round(n).toLocaleString("en-US");

// ---------- track colours and short names ----------
const PAL = {
  "Security": "#ff6b6b", "Unix/Kernel": "#bc8cff", "System Administration": "#58a6ff", "Group": "#3fb950", "Work": "#e3b341",
  "Suite": "#2dd4bf", "Web": "#f778ba", "Mobile": "#ffa657", "Web - Database": "#f778ba", "Artificial Intelligence": "#79c0ff",
  "Object Oriented Programming": "#ffa657", "Functional programming": "#d2a8ff", "Imperative programming": "#56d4dd",
};
const SHORTN = {
  "System Administration": "SysAdmin", "Object Oriented Programming": "OOP", "Functional programming": "Functional",
  "Imperative programming": "Imperative", "Web - Database": "Web · DB", "Artificial Intelligence": "AI",
};
export const GREY = "#9aa7b4";
export const SHORT = label => SHORTN[label] || label;
export const colOf = label => PAL[label] || GREY;

/** A category chip. r is how the project counts toward the track: "full", "xp" (XP total only) or "proj" (count only). */
export function chip(tr, r = "full") {
  const tt = r === "xp" ? `counts toward the ${tr.label} XP total only (not as a ${tr.label} project)`
    : r === "proj" ? `counts as a ${tr.label} project, not toward its XP total` : "";
  return `<span class="chip ${r === "xp" ? "xp" : ""}" data-c="${colOf(tr.label)}"${tt ? ` title="${esc(tt)}"` : ""}>${esc(SHORT(tr.label))}${r === "xp" ? " · XP" : ""}</span>`;
}

// ---------- DOM ----------
export const $ = id => document.getElementById(id);

// The CSP forbids style="" attributes, so markup carries data-c (a colour for var(--c)), data-w (width %) and
// data-l (left %), and paint() turns them into CSSOM styles, which the CSP allows.
export function paint(root) {
  root.querySelectorAll("[data-c],[data-w],[data-l]").forEach(el => {
    if (el.dataset.c) el.style.setProperty("--c", el.dataset.c);
    if (el.dataset.w != null) el.style.width = el.dataset.w + "%";
    if (el.dataset.l != null) el.style.left = el.dataset.l + "%";
  });
}
export function setHTML(el, html) { el.innerHTML = html; paint(el); }

// ---------- tooltip (one shared #tip element) ----------
export function showTip(html, rect) {
  const tip = $("tip");
  if (!html) { hideTip(); return; }
  setHTML(tip, html);
  tip.hidden = false;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let x = rect.left + rect.width / 2 - tw / 2, y = rect.top - th - 10;
  if (y < 8) y = rect.bottom + 10;
  x = Math.max(8, Math.min(x, innerWidth - tw - 8));
  y = Math.max(8, Math.min(y, innerHeight - th - 8));
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}
export function hideTip() { const tip = $("tip"); if (tip) tip.hidden = true; }

/** Save a JSON value as a file download. */
export function download(filename, value) {
  const blob = new Blob([JSON.stringify(value, null, 2)], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 0);
}
