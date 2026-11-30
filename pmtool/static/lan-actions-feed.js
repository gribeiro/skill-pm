// PM local board: the Activity feed's sentence for an agent started or
// stopped from a device on your network (`lan_action` events, logged by
// pmtool/lan_rules.py; the Inbox says the same, pmtool/inbox_feed.py).
import { eventKind, feature } from "/core.js";

function sentence(d) {
  var dev = d.device && typeof d.device === "object" ? d.device : {};
  return ["A device on your network (" + String(dev.addr || "?") + ") " + String(d.what || "did something")];
}

eventKind("lan_action", { sentence: sentence });

feature({ name: "lan-actions-feed", order: 291 });
