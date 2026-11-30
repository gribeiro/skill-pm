// PM local board: Activity feed sentences for what only the user decides
// about squad types (pmtool/squad_grants.py, docs/squad-types.md): a type
// accepted or withdrawn, a tool granted or revoked, and a launch or resume
// refused for its type or a tool not granted (a dry run's refusal gets no
// row). The board's task lists don't change with them (board: false).
import { eventKind, feature } from "/core.js";

function short(digest) { return String(digest || "").slice(0, 19); }

// sentence first: tests/test_server_static.py reads it before any ";".
eventKind("squad_type_accepted", {
  sentence: function (d) {
    return ["You accepted squad type " + d.type + " (" + short(d.digest) + ")" +
      (d.previous ? ", replacing the version you accepted before" : "")];
  },
  board: false
});

eventKind("squad_type_withdrawn", {
  sentence: function (d) { return ["You withdrew your acceptance of squad type " + d.type]; },
  board: false
});

eventKind("squad_grant", {
  sentence: function (d) {
    return ["You granted squad " + d.squad + " " + d.tool + " access (" + (d.adds || []).join(", ") + ")"];
  },
  board: false
});

eventKind("squad_revoke", {
  sentence: function (d) {
    return [d.why ? "Squad " + d.squad + "'s " + d.tool + " access was dropped: " + d.why
      : "You revoked squad " + d.squad + "'s " + d.tool + " access"];
  },
  board: false
});

eventKind("squad_launch_refused", {
  sentence: function (d) { return ["Squad " + d.squad + "'s lead was not started: " + (d.reason || "")]; },
  board: false,
  feed: function (d) { return !d.dry_run; }
});

feature({ name: "squad-grants-feed", order: 428 });
