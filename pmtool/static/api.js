// PM local board: the JSON API and the status UI (live dot, notice bar).

import { $ } from "/state.js";

export function api(method, path, body) {
  var opts = { method: method, cache: "no-store",
               headers: { "Accept": "application/json" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  return fetch(path, opts).then(function (r) {
    return r.text().then(function (text) {
      var data = null;
      try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
      if (!r.ok) {
        var err = new Error((data && data.error) || ("HTTP " + r.status));
        err.status = r.status;
        err.field = (data && data.field) || null; // the request field at fault
        throw err;
      }
      return data;
    });
  });
}

// ------------------------------------------------------------ status UI

// "reconnecting" shows only once it has lasted liveTiming.graceMs, so a
// server restart after a merge (about a second) doesn't flash it.
export var liveTiming = { graceMs: 4000 };
var liveTimer = null;

function showLive(s) {
  $("live").dataset.state = s;
  $("live-text").textContent = s;
}

export function setLive(s) {
  if (s === "reconnecting" && liveTimer) return; // grace period running
  if (liveTimer) { clearTimeout(liveTimer); liveTimer = null; }
  if (s === "reconnecting" && $("live").dataset.state !== s && liveTiming.graceMs > 0) {
    liveTimer = setTimeout(function () { liveTimer = null; showLive(s); }, liveTiming.graceMs);
    return;
  }
  showLive(s);
}

export function showNotice(msg) {
  $("notice-text").textContent = msg;
  $("notice").hidden = false;
}
export function clearNotice() {
  $("notice").hidden = true;
  $("notice-text").textContent = "";
}
