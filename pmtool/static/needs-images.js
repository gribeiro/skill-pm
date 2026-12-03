// PM local board: images on your answer, pasted, dropped or chosen
// (docs/spikes/needs-you-images.md, sections 5.2, 5.3, 5.5 and 8). One
// reusable control for any answer form: imageControl({project, key, zone})
// gives {node, ids(), busy(), onChange(fn), sent(), refresh()}. Put
// `node` in the form after the words; `zone` (the form) takes pastes and
// drops. Each file becomes a draft on the server (needs-images-data.js),
// so the thumbnails survive polls, re-renders and a reload; Send passes
// ids() and waits while busy(). Keyboard: "Add image" opens the file
// picker, each thumbnail has its Remove button; after Remove focus goes to
// the next Remove, else to "Add image". Paste is Cmd/Ctrl+V in the form.
import { el, feature } from "/core.js";
import { announce } from "/keys.js";
import { syncChildren } from "/reconcile.js";
import { ACCEPT, LABEL, MAX_COUNT, NOT_IMAGE, SVG, changed, entries, forget, limitWords, listDrafts, nextLocal,
         precheck, removeDraft, setDrafts, tick, upload, watch } from "/needs-images-data.js";

export var NOTE = "Images aren't checked for secrets: crop out keys, passwords and personal details before you add one.";
export var DROP_HINT = "Drop to add the image";

var seq = 0;

// opts: {project, key, zone (the element that takes pastes and drops;
// the control itself when left out), label (the list's name)}.
export function imageControl(opts) {
  var project = opts.project, key = opts.key, id = "img" + (++seq);
  var node = el("div", "img-drafts");
  node.dataset.key = key;
  var list = el("ul", "img-list");
  list.setAttribute("aria-label", opts.label || "Images in your answer");
  var input = el("input", "img-file");
  input.type = "file";
  input.multiple = true;
  input.accept = ACCEPT;
  input.hidden = true;
  input.tabIndex = -1;
  var add = el("button", "img-add", "Add image");
  add.type = "button";
  var note = el("p", "img-note", NOTE);
  note.id = id + "-note";
  add.setAttribute("aria-describedby", note.id);
  var msg = el("p", "img-msg field-error");
  msg.setAttribute("role", "status");
  msg.hidden = true;
  var hint = el("p", "img-drop-hint", DROP_HINT);
  hint.hidden = true;
  var row = el("div", "img-add-row");
  row.append(add, note);
  node.append(list, row, msg, hint, input);

  var tiles = {}, subs = [], focusAfter = null;
  // The message under the control says one thing at a time and goes when
  // it no longer applies: the next add, a remove, a Send (whose refusal,
  // such as "Keep it" with images, is about something else) or another
  // message replaces it. `said` counts those, so words worked out after
  // one of them (a batch's left-out files, read in the background) are
  // dropped; `limit` is a batch stopped at MAX_COUNT, worded again as the
  // count changes (limitWords).
  var said = 0, limit = null;

  function items() { return entries(project, key); }
  function counted() { return items().filter(function (e) { return e.state !== "failed"; }).length; }
  function say(text) {
    said++;
    limit = null;
    if (msg.textContent !== text) msg.textContent = text;
    msg.hidden = !text;
  }
  function sayLimit() {
    if (!limit) return;
    var text = limitWords(limit, counted() >= MAX_COUNT);
    if (msg.textContent !== text) msg.textContent = text;
    msg.hidden = false;
    return text;
  }

  function tileFor(e) {
    var t = tiles[e.local];
    if (!t) {
      var li = el("li", "img-tile");
      li.dataset.local = e.local;
      var box = el("span", "img-box"), img = el("img"), state = el("span", "img-state");
      img.decoding = "async";
      img.addEventListener("error", function () { box.dataset.missing = "1"; });
      // No picture until the server has it: the page's CSP allows only
      // its own origin's images (no blob: or data: URL of the file).
      box.append(img, state, el("span", "img-missing", "Image missing"));
      var err = el("p", "img-error");
      var rm = el("button", "img-remove", "Remove");
      rm.type = "button";
      rm.addEventListener("click", function () { removeOne(t.e, rm); });
      li.append(box, err, rm);
      t = tiles[e.local] = { li: li, img: img, box: box, state: state, err: err, rm: rm, e: e };
    }
    t.e = e;
    return t;
  }

  function paint(t, e, n, of) {
    var li = t.li, img = t.img;
    if (li.dataset.state !== e.state) li.dataset.state = e.state;
    if (e.id && li.dataset.id !== e.id) li.dataset.id = e.id;
    var src = e.state === "ready" && e.url ? e.url : "";
    if (e.width && img.width !== e.width) { img.width = e.width; img.height = e.height; }
    if (src && img.getAttribute("src") !== src) img.src = src;
    img.hidden = !src;
    t.box.hidden = e.state === "failed";
    if (e.missing) t.box.dataset.missing = "1";
    var desc = e.type ? LABEL[e.type] + ", " + e.width + " by " + e.height : "";
    var alt = "Image " + n + " of " + of + (desc ? ": " + desc : "");
    if (img.alt !== alt) img.alt = alt;
    var st = e.state === "uploading" ? "Adding…" : "";
    if (t.state.textContent !== st) t.state.textContent = st;
    t.state.hidden = !st;
    if (t.err.textContent !== (e.error || "")) t.err.textContent = e.error || "";
    t.err.hidden = e.state !== "failed";
    t.rm.hidden = e.state === "uploading";
    var name = e.state === "failed" ? "Remove the image that wasn't added" : "Remove image " + n;
    if (t.rm.getAttribute("aria-label") !== name) t.rm.setAttribute("aria-label", name);
  }

  function render() {
    var all = items(), shown = {}, n = 0, of = counted();
    var lis = all.map(function (e) {
      var t = tileFor(e);
      shown[e.local] = true;
      paint(t, e, e.state === "failed" ? 0 : ++n, of);
      return t.li;
    });
    Object.keys(tiles).forEach(function (k) { if (!shown[k]) delete tiles[k]; });
    syncChildren(list, lis);
    list.hidden = !lis.length;
    sayLimit();
    if (focusAfter) {
      var f = focusAfter;
      focusAfter = null;
      var next = f.local && tiles[f.local] ? tiles[f.local].rm : null;
      (next && !next.hidden ? next : add).focus();
    }
    subs.forEach(function (fn) { fn(); });
  }

  watch(project, key, render);

  // A batch (one paste, drop or choice): files go in while there is room;
  // the rest are left out and told in one message (limitWords), shown once
  // their first bytes are read and announced after the batch's own
  // "Image added" lines, so those don't cut it off.
  function addFiles(files, quiet) {
    files = Array.prototype.slice.call(files || []);
    if (!files.length) return;
    say("");
    // The form's own message (a refusal of Send) is about what was there
    // before: as with a choice changed, it goes. The file chooser's own
    // change event already says so.
    if (!quiet) node.dispatchEvent(new Event("change", { bubbles: true }));
    var mine = said, left = [], going = [];
    files.forEach(function (file) {
      if (counted() >= MAX_COUNT) { left.push(file); return; }
      var e = { local: nextLocal(), state: "uploading", error: "", since: 0 };
      items().push(e);
      changed(project, key);
      going.push(precheck(file).then(function (words) {
        if (words) throw new Error(words);
        return upload(project, key, file);
      }).then(function (img) {
        e.id = img.id; e.url = img.url; e.type = img.type; e.width = img.width; e.height = img.height;
        e.bytes = img.bytes; e.missing = !!img.missing; e.state = "ready"; e.since = tick();
        changed(project, key);
        announce("Image added, " + counted() + " of " + MAX_COUNT);
      }, function (x) {
        e.state = "failed";
        e.error = (x && x.message) || String(x);
        changed(project, key);
        announce(e.error);
      }));
    });
    if (!left.length) return;
    var b = { total: files.length, left: left.length, wrong: 0, svg: 0 };
    Promise.all(left.map(precheck)).then(function (why) {
      if (said !== mine) return;
      why.forEach(function (w) {
        if (w === SVG || w === NOT_IMAGE) b.wrong++;
        if (w === SVG) b.svg++;
      });
      limit = b;
      sayLimit();
      return Promise.all(going).then(function () {
        if (limit === b) announce(sayLimit());
      });
    });
  }

  function removeOne(e, btn) {
    var all = items(), at = all.indexOf(e);
    var after = all.slice(at + 1).concat(all.slice(0, at).reverse()).filter(function (x) { return x.state !== "uploading"; })[0];
    var hadFocus = document.activeElement === btn;
    function drop() {
      var i = items().indexOf(e);
      if (i >= 0) items().splice(i, 1);
      if (hadFocus) focusAfter = { local: after ? after.local : null };
      say("");
      changed(project, key);
      announce("Image removed");
    }
    if (!e.id || e.state === "failed") { drop(); return; }
    btn.disabled = true;
    removeDraft(project, e.id).then(drop, function (x) {
      btn.disabled = false;
      // Gone already (another tab, an expired draft): gone here too.
      if (x && x.status === 404) { drop(); return; }
      var words = (x && x.message) || String(x);
      say(words);
      announce(words);
    });
  }

  add.addEventListener("click", function () { input.click(); });
  input.addEventListener("change", function () {
    addFiles(input.files, true);
    input.value = "";
  });
  // A Send (and its refusals) is about the answer as it is now.
  if (opts.zone) opts.zone.addEventListener("submit", function () { say(""); }, true);

  var zone = opts.zone || node, depth = 0;
  function hasFiles(ev) {
    var types = ev.dataTransfer && ev.dataTransfer.types;
    return !!types && Array.prototype.indexOf.call(types, "Files") >= 0;
  }
  function dropping(on) {
    zone.classList.toggle("img-dropping", on);
    hint.hidden = !on;
  }
  zone.addEventListener("dragenter", function (ev) {
    if (!hasFiles(ev)) return;
    ev.preventDefault();
    depth++;
    dropping(true);
  });
  zone.addEventListener("dragover", function (ev) {
    if (!hasFiles(ev)) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "copy";
    dropping(true);
  });
  zone.addEventListener("dragleave", function (ev) {
    if (!hasFiles(ev)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) dropping(false);
  });
  zone.addEventListener("drop", function (ev) {
    if (!hasFiles(ev)) return;
    ev.preventDefault();
    depth = 0;
    dropping(false);
    addFiles(ev.dataTransfer.files);
  });
  // An image on the clipboard and no words: the image. Words: as typed.
  zone.addEventListener("paste", function (ev) {
    var cd = ev.clipboardData;
    if (!cd || !cd.files || !cd.files.length) return;
    if ((cd.getData("text/plain") || "").trim()) return;
    var pics = Array.prototype.filter.call(cd.files, function (f) { return /^image\//.test(f.type || ""); });
    if (!pics.length) return;
    ev.preventDefault();
    addFiles(pics);
  });

  var ctl = {
    node: node,
    ids: function () { return items().filter(function (e) { return e.state === "ready"; }).map(function (e) { return e.id; }); },
    busy: function () { return items().some(function (e) { return e.state === "uploading"; }); },
    onChange: function (fn) { subs.push(fn); },
    add: addFiles,
    sent: function () { say(""); forget(project, key); },
    refresh: function () {
      var asked = tick();
      return listDrafts(project, key).then(function (imgs) { setDrafts(project, key, imgs, asked); }, function () { /* a blip */ });
    }
  };
  render();
  ctl.refresh();
  return ctl;
}

// A file dropped in the Needs you strip but outside an open form doesn't
// leave the board (and lose what you typed): the browser's default is off.
function guard(ev) {
  if (ev.defaultPrevented) return; // a form's own drop zone took it
  var types = ev.dataTransfer && ev.dataTransfer.types;
  if (!types || Array.prototype.indexOf.call(types, "Files") < 0) return;
  if (ev.target && ev.target.closest && ev.target.closest("#needs-strip")) {
    ev.preventDefault();
    if (ev.type === "dragover") ev.dataTransfer.dropEffect = "none";
  }
}

function bind() {
  document.addEventListener("dragover", guard);
  document.addEventListener("drop", guard);
}

feature({ name: "needs-images", order: 158, bind: bind });
