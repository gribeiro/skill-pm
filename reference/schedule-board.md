## json-api.routes
700.71 | `GET /api/needs`: kind `skill_schedule` | Read-only schedule paused by repeated failures. Key `skill-schedule:JOB_ID`; includes `job`, `schedule_revision`, `body`, `href` to its history, and `command`. Resume or Remove clears it. |

## what-it-shows.list
175.1 - **Saved-job schedules**: Review and resume a saved schedule from the card menu. Schedule history at `/skills?project=PROJECT#schedule=SLUG` keeps skipped and failed attempts and links to runs. The toolbar shows the shared allowance and timer status.
