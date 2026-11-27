// PM local board: event kinds that are settings noise or belong to a panel.
// Quiet kinds (preference writes, inbox read state, saved views and
// favourites: views.js and favourites.js refresh their own menus) show
// no Activity feed row and refetch nothing; they stay in the event log and
// in `pm log`, and modules that care (display.js) still see them in
// onEvents. Request kinds keep their feed sentences but don't refetch the
// board: requests.js and ask.js refresh the Requests panel from onEvents,
// and tasks a request files arrive as their own task_add events.
import { eventKind, feature } from "/core.js";
import { quietKinds, quietSkip } from "/state.js";

// One literal call per kind: the tests read them (a new kind must still
// get a sentence or be declared here).
eventKind("pref_set", { quiet: true });
eventKind("pref_unset", { quiet: true });
eventKind("inbox_read", { quiet: true });
eventKind("inbox_unread", { quiet: true });
eventKind("inbox_snooze", { quiet: true });
eventKind("inbox_clear", { quiet: true });
eventKind("inbox_seen", { quiet: true });
eventKind("view_add", { quiet: true });
eventKind("view_update", { quiet: true });
eventKind("view_delete", { quiet: true });
eventKind("favourite_add", { quiet: true });
eventKind("favourite_move", { quiet: true });
eventKind("favourite_remove", { quiet: true });

eventKind("request_add", { board: false });
eventKind("request_update", { board: false });
eventKind("request_message", { board: false });
eventKind("request_delete", { board: false });

feature({ name: "feed-quiet", order: 280, ui: { quietKinds: quietKinds, quietSkip: quietSkip } });
