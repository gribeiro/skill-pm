// PM local board: the New squad dialog's words and checks (squad-new.js;
// docs/squad-types.md "On the board"). Pure functions, no DOM and no fetch,
// so node can run them (tests/test_squad_new.py). The type's facts come
// from squad-type-words.js, the squad page's own words for a type.
import { facts, listWords } from "/squad-type-words.js";

export var DEFAULT = "build";
// pm's built-ins in the order the picker lists them: what most squads are
// first; then your own types by name (pmtool/squad_types.py BUILTINS).
export var BUILTINS = ["build", "writing", "research", "design", "qa"];

// The name a squad gets for `text`, as pmtool/db.py slugify() makes it.
export function slug(text) {
  var s = String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
  s = s.replace(/-+/g, "-").replace(/^-+|-+$/g, "");
  return s.slice(0, 48).replace(/^-+|-+$/g, "");
}

// The hint under the name: "" while the name is kept as typed.
export function nameNote(text) {
  var t = String(text || "").trim(), s = slug(t);
  if (!t || !s || s === t) return "";
  return "It will be called " + s + ".";
}

// The paths field's text as a list of globs: one per line or comma.
export function parseScope(text) {
  var out = [];
  String(text || "").split(/[\n,]/).forEach(function (g) {
    g = g.trim();
    if (g && out.indexOf(g) < 0) out.push(g);
  });
  return out;
}

// The types the picker offers (usable), in its order, and the ones it
// can't (yours, not accepted or changed since), each by name.
export function pickable(types) {
  var ok = (types || []).filter(function (t) { return t.usable; });
  var rank = function (t) { var i = BUILTINS.indexOf(t.name); return t.built_in && i >= 0 ? i : BUILTINS.length; };
  ok.sort(function (a, b) { return rank(a) - rank(b) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0); });
  var waiting = (types || []).filter(function (t) { return !t.usable; }).map(function (t) { return t.name; }).sort();
  return { types: ok, waiting: waiting };
}

// One plain line for a type: what the squad does (the type's own
// description) and how it delivers, in the squad page's words.
export function typeLine(t) {
  var f = {}, out = [];
  facts(t, null).forEach(function (x) { f[x[0]] = x[1]; });
  if (f.Delivers) out.push("Delivers " + f.Delivers);
  if (f["Reviewed by"]) out.push("reviewed by " + f["Reviewed by"]);
  var tail = out.join(", ");
  var desc = String(t.description || "").trim();
  if (desc && !/[.!?]$/.test(desc)) desc += ".";
  return (desc ? desc + " " : "") + (tail ? tail + "." : "");
}

// What a type asks for that you grant per squad, after it is created.
export function needsLine(t, name) {
  var needs = (t && t.needs) || [];
  if (!needs.length) return "";
  var words = needs.map(function (n) { return n === "web" ? "web access" : n + " access"; });
  return "It asks for " + listWords(words) + ": grant it in a terminal with pm squad grant " +
    (slug(name) || "NAME") + " " + needs.join(" ") + " before its lead starts.";
}

// The paths a type suggests, as the field's text ("" for none).
export function suggested(t) { return ((t && t.scope) || []).join("\n"); }

// The dialog's checks before it sends: {field: message} ({} when fine).
export function check(v) {
  var out = {};
  if (!String(v.name || "").trim()) out.name = "Give the squad a name.";
  else if (!slug(v.name)) out.name = "A name needs at least one letter or digit, for example docs or grant-writing.";
  if (!v.type) out.type = "Pick a type.";
  return out;
}

// The sentence said once the squad exists.
export function createdText(row) {
  var t = row && row.type && row.type.name;
  return "Squad " + row.name + " created" + (t ? ", type " + t : "") + ". Its lead hasn't started: start it when you are ready.";
}
