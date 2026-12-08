// Settings: the two consents, Refresh from 42, Download my data, Delete everything, Log out.
//
// app gives: me, store, refresh(), exportPlan().

import {api} from "./api.js";
import {forgetBrowser, refreshLists} from "./store.js";
import {$, fmtWhen} from "./util.js";

export function renderSettings(app) {
  const me = app.me, c = me.consents || {};
  $("setWho").textContent = me.login + (me.campus ? ` · ${me.campus}` : "");
  $("setRead").textContent = fmtWhen(me.fetched_at);
  $("setSave").checked = !!c.save;
  $("setStats").checked = !!c.save && !!c.stats;
  $("setStats").disabled = !c.save;
  $("adminLink").hidden = !me.is_admin;
}

function open(app) {
  renderSettings(app);
  $("consentMsg").textContent = "";
  $("refreshMsg").textContent = "";
  $("settings").hidden = false;
  $("setClose").focus();
}
export function closeSettings() { $("settings").hidden = true; }

/** Record a consent change, then move the plan to where it now lives (server or this browser). */
async function setConsent(app, save, stats) {
  const msg = $("consentMsg");
  msg.textContent = "";
  try {
    await app.store.flush();   // a pending autosave goes first, so it can't reach the server after the change
    await api.put("/api/consent", {save, stats});
    const was = !!(app.me.consents || {}).save;
    app.me.consents = {save, stats};
    if (was !== save) {
      await app.store.setServer(save);
      await refreshLists(app);
    }
    msg.textContent = !save ? "Server copy deleted. Plan kept in this browser." : "Saved.";
  } catch (e) {
    if (e.status !== 401) msg.textContent = `Not changed: ${e.message}`;
  }
  renderSettings(app);
}

export function initSettings(app) {
  $("settingsBtn").addEventListener("click", () => open(app));
  $("setClose").addEventListener("click", closeSettings);
  $("settings").addEventListener("click", e => { if (e.target === $("settings")) closeSettings(); });
  addEventListener("keydown", e => { if (e.key === "Escape" && !$("settings").hidden) closeSettings(); });

  $("setSave").addEventListener("change", e => {
    const on = e.target.checked;
    if (!on && !confirm("Delete your plans and 42 data from the server? This browser keeps the current plan.")) {
      e.target.checked = true;
      return;
    }
    setConsent(app, on, on && $("setStats").checked);
  });
  $("setStats").addEventListener("change", e => setConsent(app, true, e.target.checked));

  $("refreshBtn").addEventListener("click", async () => {
    const msg = $("refreshMsg"), btn = $("refreshBtn");
    btn.disabled = true;
    msg.textContent = "reading…";
    try {
      await app.refresh();
      msg.textContent = "up to date";
      renderSettings(app);
    } catch (e) {
      msg.textContent = e.code === "cooldown" ? "try again in a minute" : e.status === 401 ? "" : `failed: ${e.message}`;
    } finally {
      btn.disabled = false;
    }
  });

  $("deleteAllBtn").addEventListener("click", async () => {
    if (!confirm("Delete everything about you and log out? This can't be undone.")) return;
    app.store.cancel();
    try {
      await api.del("/api/me");
      forgetBrowser(app.me.login);
      location.replace("/");
    } catch (e) {
      if (e.status !== 401) alert(`Nothing was deleted: ${e.message}`);
    }
  });

  $("logoutBtn").addEventListener("click", async () => {
    await app.store.flush();
    try { await api.post("/auth/logout"); } catch { /* signed out either way */ }
    location.replace("/");
  });
}
