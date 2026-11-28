// PM local board: the knowledge base's read events (pmtool/kb_brief.py;
// docs/kb/design.md section 8). kb_brief (pm built a brief: which entries,
// for which task and run) and kb_read (an agent ran `pm kb show`) are
// logged for the later evaluation of the knowledge base, not for people:
// quiet, so the Activity feed shows no row and the poll refetches nothing.
// They stay in the event log and `pm log`.
import { eventKind, feature } from "/core.js";

// One literal call per kind: the tests read them.
eventKind("kb_brief", { quiet: true });
eventKind("kb_read", { quiet: true });

feature({ name: "kb-reads", order: 265 });
