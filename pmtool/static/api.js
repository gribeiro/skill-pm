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

export function setLive(s) {
  var node = $("live");
  node.dataset.state = s;
  $("live-text").textContent = s;
}

export function showNotice(msg) {
  $("notice-text").textContent = msg;
  $("notice").hidden = false;
}
export function clearNotice() {
  $("notice").hidden = true;
  $("notice-text").textContent = "";
}
