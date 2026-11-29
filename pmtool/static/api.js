// PM local board: the JSON API and the status UI (live dot, notice bar).

import { $ } from "/state.js";

// Board writes carry the page token (X-PM-Token) the server put in this
// page's <meta name="pm-write-token">; without it the server refuses the
// write (403 + X-PM-Token-Refused), so only the board writes through the
// API: agents write through `pm`. A server restart (pm serve --ensure, a
// merge) makes a new token: a refused write fetches the page again, takes
// its token and retries once, so nothing the user typed is lost and every
// tab recovers on its own.
var TOKEN_META = 'meta[name="pm-write-token"]';
var token = typeof document !== "undefined" ? readToken(document) : "";
var refreshing = null;

function readToken(doc) {
  var m = doc && doc.querySelector(TOKEN_META);
  return (m && m.getAttribute("content")) || "";
}

// The headers a write sends (also for prefs.js's keepalive save).
export function writeHeaders(h) {
  h = h || {};
  if (token) h["X-PM-Token"] = token;
  return h;
}

// Fetch the page again for the current server's token (one at a time).
export function refreshToken() {
  if (!refreshing) {
    refreshing = fetch("/", { cache: "no-store", headers: { "Accept": "text/html" } })
      .then(function (r) { return r.ok ? r.text() : ""; })
      .then(function (html) {
        var t = html ? readToken(new DOMParser().parseFromString(html, "text/html")) : "";
        if (t) {
          token = t;
          var m = document.querySelector(TOKEN_META);
          if (m) m.setAttribute("content", t);
        }
        return t;
      }, function () { return ""; })
      .then(function (t) { refreshing = null; return t; });
  }
  return refreshing;
}

function send(method, path, body, retried) {
  var opts = { method: method, cache: "no-store",
               headers: { "Accept": "application/json" } };
  if (method !== "GET" && method !== "HEAD") writeHeaders(opts.headers);
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  var sent = opts.headers["X-PM-Token"] || "";
  return fetch(path, opts).catch(function (e) { throw unreachable(method, e); }).then(function (r) {
    if (r.status === 403 && r.headers.get("X-PM-Token-Refused") && !retried) {
      // A token from an earlier server: another tab may have refreshed it.
      if (token && token !== sent) return send(method, path, body, true);
      return refreshToken().then(function (t) {
        return t && t !== sent ? send(method, path, body, true) : answer(r);
      });
    }
    return answer(r);
  });
}

// fetch() failed with no answer (pm serve stopped or restarting, the
// network down): one plain sentence for every caller instead of the
// browser's own "Failed to fetch" / "Load failed". A write says it wasn't
// saved; err.network marks it, err.status stays unset (no answer).
export var UNREACHABLE = "Couldn't reach the board server.";
export var NOT_SAVED = UNREACHABLE + " Your change wasn't saved; try again when it's back.";

// A failed call's text for the user: `prefix` + the server's message (+
// `suffix`), or the network sentence alone when no answer came
// (err.network), never "Couldn't update X: Couldn't reach the board
// server. ...". Every caller that words an API error goes through it
// (tests/test_leftovers_s13.py greps for stragglers).
export function errorText(prefix, err, suffix) {
  if (err && err.network) return err.message;
  return prefix + ((err && err.message) || String(err)) + (suffix || "");
}

function unreachable(method, cause) {
  var err = new Error(method === "GET" || method === "HEAD" ? UNREACHABLE : NOT_SAVED);
  err.network = true;
  err.cause = cause;
  return err;
}

function answer(r) {
  return r.text().then(function (text) {
    var data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (!r.ok) {
      var err = new Error((data && data.error) || ("HTTP " + r.status));
      err.status = r.status;
      err.field = (data && data.field) || null; // the request field at fault
      err.body = data; // the whole answer (a 409's reason and details)
      throw err;
    }
    return data;
  });
}

export function api(method, path, body) {
  return send(method, path, body, false);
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
