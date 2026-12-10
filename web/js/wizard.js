// The first-visit wizard: 1. what we may keep (save, statistics), 2. which RNCP title (four cards showing what
// the student already counts), 3. their pace. It resolves with the answers; the builder then opens with an
// empty plan.
//
// app gives: me, rules, lv, bySlug, done.

import {api} from "./api.js";
import {standing} from "./coverage.js";
import {$, YM, esc, fmt, SHORT, colOf, setHTML, currentMonth} from "./util.js";

let app = null, finish = null;
const st = {step: 1, rncp: null, targetTouched: false};

function show(step) {
  st.step = step;
  document.querySelectorAll("#wizard .wz-step").forEach(el => { el.hidden = +el.dataset.step !== step; });
  document.querySelectorAll("#wzSteps li").forEach(li => {
    li.classList.toggle("on", +li.dataset.step === step);
    li.classList.toggle("done", +li.dataset.step < step);
  });
  window.scrollTo({top: 0});
}

function renderTitles() {
  const {me, rules} = app;
  setHTML($("wzTitles"), rules.order.map(id => {
    const t = rules.titles[id], s = standing(app, t, me.level), evOk = me.events >= t.events;
    const lines = s.tracks.map(({tr, cv, ok}) => `<li><span class="tcol" data-c="${colOf(tr.label)}">${esc(SHORT(tr.label))}</span>`
      + `<span class="${ok ? "ok" : "warn"}">${cv.proj}/${tr.proj} proj${tr.xp != null ? ` · ${fmt(cv.xp)}/${fmt(tr.xp)} XP` : ""}</span></li>`).join("");
    return `<button class="tcard ${st.rncp === id ? "on" : ""}" data-rncp="${esc(id)}">
      <span class="tc-name">${esc(t.name)}</span>
      <span class="meta">${esc(t.tracks_label)}</span>
      <ul class="tc-list">${lines}
        <li><span>Level</span><span class="${s.levelOk ? "ok" : "warn"}">${me.level.toFixed(2)} / ${t.level}</span></li>
        <li><span>Events</span><span class="${evOk ? "ok" : "warn"}">${me.events} / ${t.events}</span></li>
      </ul></button>`;
  }).join(""));
  $("wzNext2").disabled = !st.rncp;
}

async function saveConsent() {
  const save = $("wzSave").checked, stats = save && $("wzStats").checked, msg = $("wzMsg1");
  msg.hidden = true;
  $("wzNext1").disabled = true;
  try {
    await api.put("/api/consent", {save, stats});
    app.me.consents = {save, stats};
    renderTitles();
    show(2);
  } catch (e) {
    if (e.status !== 401) { msg.textContent = `Your choice couldn't be recorded: ${e.message}`; msg.hidden = false; }
  } finally {
    $("wzNext1").disabled = false;
  }
}

function done() {
  const {me, rules} = app;
  const num = (id, d) => { const n = parseFloat($(id).value); return n > 0 ? n : d; };
  const deadline = $("wzDeadline").value, events = parseInt($("wzEvents").value, 10);
  const ev = Number.isFinite(events) && events >= 0 ? events : me.events;
  finish({
    rncp: st.rncp,
    target: num("wzTarget", rules.titles[st.rncp].level),
    hoursPerWeek: Math.max(0.5, num("wzHours", 10)),
    paceFactor: Math.min(5, Math.max(0.1, num("wzPace", 1))),
    deadline: YM.test(deadline) ? deadline : null,
    events: ev === me.events ? null : ev,    // unchanged: keep following what 42 says
  });
}

function wire() {
  const save = $("wzSave"), stats = $("wzStats");
  save.addEventListener("change", () => { stats.disabled = !save.checked; if (!save.checked) stats.checked = false; });
  $("wzNext1").addEventListener("click", saveConsent);
  $("wzTitles").addEventListener("click", e => {
    const c = e.target.closest("[data-rncp]");
    if (!c) return;
    st.rncp = c.dataset.rncp;
    if (!st.targetTouched) $("wzTarget").value = app.rules.titles[st.rncp].level;
    renderTitles();
  });
  $("wzNext2").addEventListener("click", () => { if (st.rncp) show(3); });
  $("wzTarget").addEventListener("input", () => { st.targetTouched = true; });
  $("wizard").addEventListener("click", e => { if (e.target.closest("[data-back]")) show(st.step - 1); });
  $("wzDone").addEventListener("click", done);
}

/** Run the wizard; resolves with {rncp, target, hoursPerWeek, paceFactor, deadline, events}. */
export function runWizard(a) {
  const first = !app;
  app = a;
  if (first) wire();
  const c = app.me.consents || {};
  $("wzSave").checked = !!c.save;
  $("wzStats").checked = !!c.save && !!c.stats;
  $("wzStats").disabled = !c.save;
  $("wzHours").value = 10;
  $("wzPace").value = 1;
  $("wzEvents").value = app.me.events;
  const bh = app.me.blackhole;                 // 42's blackhole month, as the default deadline
  $("wzDeadline").value = YM.test(bh || "") && bh >= currentMonth() ? bh : "";
  show(1);
  return new Promise(resolve => { finish = resolve; });
}
