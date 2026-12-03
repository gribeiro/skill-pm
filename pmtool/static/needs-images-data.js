// PM local board: the drafts behind the image control (needs-images.js;
// pmtool/images.py, docs/spikes/needs-you-images.md, sections 3, 5.1 to
// 5.3). A draft is a server row made by POST /api/images/<p>?key=KEY with
// the file's bytes as the body, so it survives polls, re-renders and
// reloads (GET /api/images/<p>?key=KEY lists them again). Here: the limits
// and refusal words (equal to pmtool/images.py's: tests compare them), a
// look at the file's first bytes before it is sent (the server checks
// everything again), the upload, list and remove calls, and the state of
// each item's drafts, kept per project and key for whichever control
// shows them now.
import { api, enc, feature } from "/core.js";
import { refreshToken, writeHeaders } from "/api.js";

export var MAX_BYTES = 8388608;          // images.MAX_BYTES
export var MAX_COUNT = 6;                // images.MAX_COUNT
export var ACCEPT = "image/png,image/jpeg,image/webp,image/gif";
export var LABEL = { png: "PNG", jpeg: "JPEG", webp: "WebP", gif: "GIF" };
export var NAME = "This file";           // images.BOARD_NAME
export var TOO_MANY = "An answer can carry at most 6 images: remove one to add another.";
export var SVG = NAME + " is an SVG image, and SVG isn't accepted because it can carry scripts. Export it as PNG and add that.";
export var NOT_IMAGE = NAME + " isn't a PNG, JPEG, WebP or GIF image (pm looks at what is in the file, not its name), so it wasn't added.";
export var EMPTY = NAME + " is empty.";
// A batch stopped at MAX_COUNT: one message for every file left out.
// b: {total (files in the batch), left (not added), wrong (of those, not
// a PNG, JPEG, WebP or GIF), svg (of those wrong, SVG)}; full: the answer
// still holds MAX_COUNT (else "remove one" doesn't apply). One file alone
// at the limit is TOO_MANY, as the server says it.
export function limitWords(b, full) {
  var head = TOO_MANY.split(":")[0], tail = full ? ": remove one to add another." : ".";
  var words = b.total === 1 ? (full ? TOO_MANY : head + ", so the file wasn't added.") :
    head + ", so " + (b.left === b.total ? "the " + b.total + " files weren't added" :
      b.left + " of the " + b.total + " files " + (b.left === 1 ? "wasn't" : "weren't") + " added") + tail;
  if (!b.wrong) return words;
  var one = b.wrong === 1, who = b.left === 1 ? "That file" : "Of those, " + b.wrong;
  return words + " " + who + (b.svg === b.wrong ?
    (one ? " is an SVG image" : " are SVG images") + ", and SVG isn't accepted because it can carry scripts: export " +
      (one ? "it" : "them") + " as PNG." :
    (one ? " isn't a PNG, JPEG, WebP or GIF image, so it" : " aren't PNG, JPEG, WebP or GIF images, so they") +
      " can't be added at all.");
}
// needs_ask.KEEP_NO_IMAGES: the answer that sends nothing takes none.
export var KEEP_NO_IMAGES = "“Keep it” sends nothing, so it takes no images: remove them or pick another answer.";

// images.fmt_size: MB with one decimal from 1 MB up, else KB.
export function fmtSize(n) {
  return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : (n / 1024).toFixed(1) + " KB";
}
export function tooLarge(n) {
  return NAME + " is " + fmtSize(n) + "; an image can be at most 8 MB. Crop it or save it as JPEG, then add it again.";
}

function starts(b, sig, at) {
  for (var i = 0; i < sig.length; i++) if (b[(at || 0) + i] !== sig[i]) return false;
  return true;
}
function ascii(s) { return s.split("").map(function (c) { return c.charCodeAt(0); }); }

// The refusal words for `file` from its size and first bytes, or "" when
// it may be a PNG, JPEG, WebP or GIF (images.check decides on the server).
export function precheck(file) {
  if (!file.size) return Promise.resolve(EMPTY);
  if (file.size > MAX_BYTES) return Promise.resolve(tooLarge(file.size));
  return file.slice(0, 256).arrayBuffer().then(function (buf) {
    var b = new Uint8Array(buf);
    if (starts(b, [0x89, 0x50, 0x4e, 0x47]) || starts(b, ascii("GIF8")) || starts(b, [0xff, 0xd8, 0xff]) ||
        (starts(b, ascii("RIFF")) && starts(b, ascii("WEBP"), 8))) return "";
    var text = String.fromCharCode.apply(null, b).replace(/^﻿|^\xEF\xBB\xBF/, "").replace(/^\s+/, "");
    if (/^<svg/i.test(text) || (/^<\?xml/i.test(text) && /<svg/i.test(text))) return SVG;
    return NOT_IMAGE;
  }, function () { return ""; });
}

function base(project) { return "/api/images/" + enc(project); }

// POST the file's bytes; a refused page token (a restarted server) is
// fetched again once, as api.js does. Resolves the image, rejects an
// Error with the server's words.
export function upload(project, key, file) {
  var path = base(project) + "?key=" + enc(key);
  function go(retried) {
    return fetch(path, { method: "POST", cache: "no-store", body: file,
      headers: writeHeaders({ "Content-Type": "application/octet-stream", "Accept": "application/json" }),
    }).then(function (r) {
      if (r.status === 403 && r.headers.get("X-PM-Token-Refused") && !retried) {
        return refreshToken().then(function (t) { return t ? go(true) : answer(r); });
      }
      return answer(r);
    }, function () {
      var e = new Error("Couldn't reach the board server, so the image wasn't added.");
      e.network = true;
      throw e;
    });
  }
  return go(false).then(function (d) { return d.image; });
}

function answer(r) {
  return r.text().then(function (text) {
    var d = null;
    try { d = text ? JSON.parse(text) : null; } catch (e) { d = null; }
    if (!r.ok) {
      var err = new Error((d && d.error) || "The image wasn't added (HTTP " + r.status + ").");
      err.status = r.status;
      throw err;
    }
    return d;
  });
}

export function listDrafts(project, key) {
  return api("GET", base(project) + "?key=" + enc(key)).then(function (d) { return d.images || []; });
}

export function removeDraft(project, id) {
  return api("DELETE", base(project) + "/" + enc(id));
}

// ------------------------------------------------------------ state
// Per "project\nkey": {items: [entry], view: fn}. An entry is {local, id,
// url, type, width, height, state: uploading|ready|failed, error, since
// (a counter)}. No object or data URL of a file: the page's CSP shows
// only its own origin's images, so a thumbnail is the server's copy. `view`
// is the control that shows this key now (the newest one mounted): it
// re-renders on every change.
var drafts = {}, seq = 0;

function slot(project, key) {
  var k = project + "\n" + key;
  return drafts[k] || (drafts[k] = { items: [], view: null });
}

export function entries(project, key) { return slot(project, key).items; }
export function watch(project, key, fn) { slot(project, key).view = fn; }
export function changed(project, key) {
  var s = slot(project, key);
  if (s.view) s.view();
}
export function nextLocal() { return "l" + (++seq); }
export function tick() { return ++seq; }

function fromServer(img) {
  return { local: img.id, id: img.id, url: img.url, type: img.type, width: img.width, height: img.height,
           bytes: img.bytes, missing: !!img.missing, state: "ready", error: "", since: 0 };
}

// The server's drafts of a key (a GET started at tick `asked`, an Undo):
// they are the ready ones, in the server's order; uploads in flight and
// refusals stay after them, and so does one that became ready after the
// GET was asked (it is on the server, not in that answer).
export function setDrafts(project, key, images, asked) {
  var s = slot(project, key), byId = {};
  s.items.forEach(function (e) { if (e.id) byId[e.id] = e; });
  var out = images.map(function (img) {
    var have = byId[img.id];
    if (have) { delete byId[img.id]; return have; }
    return fromServer(img);
  });
  s.items.forEach(function (e) {
    if (!e.id || (byId[e.id] && asked !== undefined && e.since > asked)) out.push(e);
  });
  s.items = out;
  changed(project, key);
}

// Sent with an answer: they are the answer's now, not drafts.
export function forget(project, key) {
  var s = slot(project, key);
  s.items = [];
  changed(project, key);
}

feature({ name: "needs-images-data", order: 157 });
