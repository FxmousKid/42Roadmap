// The landing page: what the app does, the required consent to read the student's public 42 data (the login
// button stays disabled until it's ticked), a link to the privacy page, and a dev login on localhost only.
// Login failures (cancelled, not a 42cursus student, 42 unavailable) are explained by the server's own pages.

import {$} from "./util.js";

const LOGIN_URL = "/auth/42?read_consent=1&next=/";
const REAUTH = "Your session ended. Log in again to read your 42 data.";

let wired = false;

function wire() {
  wired = true;
  const box = $("readConsent"), btn = $("loginBtn");
  box.addEventListener("change", () => { btn.disabled = !box.checked; });
  btn.addEventListener("click", () => { if (box.checked) location.href = LOGIN_URL; });
  $("devLogin").hidden = !["localhost", "127.0.0.1"].includes(location.hostname);
}

/** Fill the landing section. code: the API error that sent the student here ("reauth" gets a word of explanation). */
export function renderLanding(code) {
  if (!wired) wire();
  const msg = $("landingMsg");
  msg.textContent = code === "reauth" ? REAUTH : "";
  msg.hidden = code !== "reauth";
  $("loginBtn").disabled = !$("readConsent").checked;
}
