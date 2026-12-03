// PM local board: saved-job definition changes stay out of the Activity feed.
import { eventKind, feature } from "/core.js";

eventKind("skill_job_add", { quiet: true });
eventKind("skill_job_edit", { quiet: true });
eventKind("skill_job_copy", { quiet: true });
eventKind("skill_job_delete", { quiet: true });

feature({ name: "skill-events", order: 701 });
