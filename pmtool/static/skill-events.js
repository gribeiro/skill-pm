// PM local board: saved-job definition and run events stay out of the Activity feed.
import { eventKind, feature } from "/core.js";

eventKind("skill_job_add", { quiet: true });
eventKind("skill_job_edit", { quiet: true });
eventKind("skill_job_copy", { quiet: true });
eventKind("skill_job_delete", { quiet: true });
// Saved job runs: the Skill board's history shows them, not the feed.
eventKind("skill_run_start", { quiet: true });
eventKind("skill_run_running", { quiet: true });
eventKind("skill_run_question", { quiet: true });
eventKind("skill_run_answer", { quiet: true });
eventKind("skill_run_stopping", { quiet: true });
eventKind("skill_run_end", { quiet: true });
eventKind("skill_export", { quiet: true });

feature({ name: "skill-events", order: 701 });
