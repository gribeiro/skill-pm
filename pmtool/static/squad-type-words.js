// PM local board: a squad's type in words (docs/squad-types.md;
// docs/design/squads.md section 19). The squads read gives each squad row
// `type` (its name, where its file comes from, its digest, `acceptance` and
// `grants`; pmtool/squad_type_use.py); this module turns it into the badge's
// word, the facts the squad page's disclosure lists, and the lines that say
// why a lead won't start, each with the command you run in a terminal (the
// board can't accept a type or grant a tool, by design). Pure functions, no
// DOM, no fetch, no imports, so node can run it
// (tests/test_squads_page_type.py); squad-type.js draws it.

export var DEFAULT = "build";

// What each need asks for, in words, and the tools a grant adds
// (pmtool/squad_grants.py TOOLS).
var NEEDS = { web: ["web access", "WebFetch, WebSearch"] };

var ORIGINS = { "built-in": "pm's built-in type", user: "your own file", project: "the repository's file" };
var DELIVERS = { branch: "a branch, merged when it passes", document: "a document", decision: "a decision you make" };
var REVIEWS = { tests: "the project's tests", checklist: "its Done when checklist", agent: "a second worker",
                user: "you" };

// "A", "A and B", "A, B and C".
export function listWords(items) {
  if (items.length < 2) return items.join("");
  return items.slice(0, -1).join(", ") + " and " + items[items.length - 1];
}

// The badge's word on the Squads list: the type's name, or "" for `build`,
// the type of every squad that names none (on every row it would be noise;
// the squad's page always shows it).
export function badgeWord(t) {
  if (!t || !t.name) return "";
  return t.name === DEFAULT ? "" : t.name;
}

// "sha256:962126ffae15…" (the full digest goes in a title and Copy).
export function shortDigest(d) {
  if (!d) return "";
  var m = /^(sha256:)([0-9a-f]+)$/.exec(d);
  return m && m[2].length > 12 ? m[1] + m[2].slice(0, 12) + "…" : d;
}

export function originWords(origin) { return ORIGINS[origin] || "a file"; }

// Whether the user's acceptance is needed and given, in words.
export function acceptanceWords(a) {
  if (!a) return "";
  if (a.state === "built in") return "Not needed: it ships with pm";
  if (a.state === "accepted") return "You accepted this version";
  if (a.state === "changed") return "Changed since you accepted it (you accepted " + shortDigest(a.accepted_digest) + ")";
  return "Not accepted yet";
}

// What the type asks for and what this squad was granted.
export function needsWords(t) {
  var g = (t && t.grants) || {}, needed = g.needed || (t && t.needs) || [];
  if (!needed.length) return "";
  return listWords(needed.map(function (n) {
    var w = NEEDS[n] || [n + " access", ""];
    var got = (g.granted || []).indexOf(n) >= 0;
    return w[0] + (w[1] ? " (" + w[1] + ")" : "") + (got ? ": granted to this squad" : ": not granted to this squad");
  }));
}

// The disclosure's facts as [[label, text, kind, path]]: kind "code" for
// a command or globs, "digest" for the digest (short, full in its title);
// `path`, the file's, after the words. `t` is the squad row's type; `full`
// the type's text (the squad-types read), when it has loaded.
export function facts(t, full) {
  var src = full || t || {}, out = [];
  out.push(["From", originWords(src.origin), "", src.path || ""]);
  if (src.digest) out.push(["Digest", src.digest, "digest"]);
  var acc = acceptanceWords(t && t.acceptance);
  if (acc) out.push(["Your acceptance", acc, ""]);
  if (src.delivers) out.push(["Delivers", DELIVERS[src.delivers] || src.delivers, ""]);
  if (src.review && src.review.length) {
    out.push(["Reviewed by", listWords(src.review.map(function (r) { return REVIEWS[r] || r; })), ""]);
  }
  var needs = needsWords(Object.assign({}, src, { grants: t && t.grants }));
  if (needs) out.push(["Asks for", needs, ""]);
  if (src.check) out.push(["Check command", src.check, "code"]);
  if (src.scope && src.scope.length) out.push(["Default scope", src.scope.join(", "), "code"]);
  if (src.template) out.push(["Tasks start from", "the " + src.template + " template", ""]);
  return out;
}

// The lines that say why squad `squad`'s lead won't start or resume
// because of its type, each {key, text, fix, bad}: `fix` the command you
// run in a terminal (with Copy). [] when nothing stops it.
export function notes(squad, t) {
  if (!t) return [];
  var out = [], name = t.name || "", a = t.acceptance || null;
  var head = "The lead won't start or resume: ";
  if (a && a.state === "changed") {
    out.push({ key: "changed", bad: true, fix: "pm squad type accept " + name,
               text: head + "its type " + name + " changed since you accepted it. Read it again, then accept this version in a terminal:" });
  } else if (a && a.state === "not accepted") {
    out.push({ key: "not-accepted", bad: true, fix: "pm squad type accept " + name,
               text: head + "its type " + name + " comes from " + originWords(t.origin) +
                     " and is not accepted yet. Read it, then accept it in a terminal:" });
  } else if (!t.usable && !t.digest && /^no squad type /.test(t.problem || "")) {
    // A type the board can't see: most likely the repository's own file.
    out.push({ key: "unseen", bad: false, fix: name ? "pm squad type show " + name : "",
               text: "The board can't see squad type " + (name || "(none)") + ": it reads pm's built-in types and your " +
                     "own, not the repository's (it has no checkout of the project). Read it in the repository with:" });
  } else if (!t.usable) {
    out.push({ key: "unusable", bad: true, fix: "", text: head + (t.problem || "pm can't use its type") + "." });
  }
  var g = t.grants || {};
  (g.missing || []).forEach(function (n) {
    var w = NEEDS[n] || [n + " access"];
    out.push({ key: "grant-" + n, bad: true, fix: "pm squad grant " + squad + " " + n,
               text: head + "its type " + name + " asks for " + w[0] + ", which you haven't granted to this squad. " +
                     "Grant it in a terminal:" });
  });
  return out;
}
