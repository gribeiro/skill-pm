// PM local board: the Activity sentence for a refused PM claim
// (role_refused, pmtool/claim_refusals.py): a host session asked for the
// PM role, by `pm pm claim` or a PM-only command, and another session
// kept it. One event per session per 10 minutes (docs/hosts.md).
import { eventKind, feature } from "/core.js";

var NAMES = { "claude-code": "Claude Code", codex: "Codex", antigravity: "Antigravity" };

function who(d, k, s) {
  var name = NAMES[d[k]] || d[k] || "a host";
  var sid = String(d[s] || "").slice(0, 8);
  return sid ? name + " session " + sid : name + " session with no id";
}

eventKind("role_refused", { board: false, sentence: function (d) {
  var holder = d.pm_host ? who(d, "pm_host", "pm_session") : "";
  return [who(d, "host", "session") + " asked to be the PM and was refused" +
          (holder ? ": " + holder + " is the PM" : "")];
} });

feature({ name: "hosts-refused", order: 761 });
