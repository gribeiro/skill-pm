// PM local board: saved-job schedule events belong to the schedule history.
import { eventKind, feature } from "/core.js";

eventKind("skill_schedule_change", { quiet: true, board: false });
eventKind("skill_schedule_attempt", { quiet: true, board: false });

feature({ name: "skill-schedule-events", order: 702 });
