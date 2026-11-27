// PM local board: a sprint's name inside a sentence. Sprints are often
// named "Sprint 3" already, so "Sprint " + name would say "Sprint Sprint 3";
// sprintLabel() adds the word only when the name does not start with it
// ("Sprint 3" stays "Sprint 3", "S2" becomes "Sprint S2", or "sprint S2"
// with lower set, for the middle of a sentence). cmdk.js, bulk-model.js
// and bulk-write.js repeat the one test inline: their node tests load them
// without this module.
export function sprintLabel(name, lower) {
  name = String(name == null ? "" : name);
  if (/^sprint\b/i.test(name.trim())) return name;
  return (lower ? "sprint " : "Sprint ") + name;
}
