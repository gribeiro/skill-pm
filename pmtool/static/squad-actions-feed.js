// PM local board: the Activity feed's sentence for a squad lead started,
// stopped or resumed from the board (`squad_board` events, logged by
// pmtool/squad_actions.py with source local-board): who did it, and what
// came of it, and the device on your network that asked, when one did.
import { eventKind, feature } from "/core.js";

var DID = { start: "started", resume: "resumed", stop: "stopped" };
var TRIED = { start: "start", resume: "resume", stop: "stop" };

function sentence(d) {
  var who = "the lead of squad " + String(d.squad || "?");
  var from = d.device && d.device.addr ? " from a device on your network (" + String(d.device.addr) + ")" : "";
  if (d.ok === false) {
    return ["You tried to " + (TRIED[d.action] || "change") + " " + who + " on the board" + from + ": " +
            String(d.text || d.why || "it didn't work")];
  }
  var s = "You " + (DID[d.action] || "changed") + " " + who + " on the board" + from;
  if (d.action === "stop" && d.was_running === false) s += " (it was not running)";
  else if (d.pid && d.action !== "stop") s += " (pid " + d.pid + ")";
  return [s];
}

eventKind("squad_board", { sentence: sentence });

feature({ name: "squad-actions-feed", order: 290 });
