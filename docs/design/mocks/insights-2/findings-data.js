// The findings the insights cite: GET /api/insights/findings?window=all for
// servicepm, as the engine (pmtool/findings.py) returned it on 29 Nov 2026 at
// 02:13 UTC, unchanged (only the payload's questions list, which repeats the
// findings, is left out). findings.js renders it with the first design
// (docs/design/insights.md) as it is.
/* eslint-disable */
var FINDINGS = {
 "generated": "2026-11-29T02:13:11Z",
 "window": {
  "kind": "all",
  "label": "all sprints",
  "phrase": "in all sprints",
  "since": null,
  "sprints": [
   "Sprint 2",
   "Sprint 3",
   "Sprint 4",
   "Sprint 5",
   "Sprint 1",
   "Sprint 6",
   "Sprint 7",
   "Sprint 8",
   "Sprint 9",
   "Sprint 10",
   "Sprint 11",
   "Sprint 12",
   "Sprint 13",
   "Sprint 14",
   "Sprint 15",
   "Sprint 16",
   "Sprint 17",
   "Sprint 18"
  ]
 },
 "notes": [
  {
   "question": "wrong",
   "text": "58 QA bugs have no label, parent task or related task to group them by area."
  },
  {
   "question": "cost",
   "text": "Too little history to compare worker time in Sprint 2 to Sprint 9: fewer than 5 sprints before each of them recorded any worker time."
  },
  {
   "question": "cost",
   "text": "Too little history to compare money in Sprint 2 to Sprint 13: fewer than 5 sprints before each of them recorded a cost."
  }
 ],
 "findings": [
  {
   "id": "came_back:board-requests-hidden-from-pm",
   "kind": "came_back",
   "question": "wrong",
   "sentence": "The problem “Board requests hidden from the PM by a list filter” has needed 5 attempts (2 failed, 2 worked); the latest, on 28 Nov, failed: “pm request wait and needs_pm were meant to cover approved roadmap goals through a hook”.",
   "claim": "The problem “Board requests hidden from the PM by a list filter” has needed 5 attempts (2 failed, 2 worked)",
   "detail": "the latest, on 28 Nov, failed: “pm request wait and needs_pm were meant to cover approved roadmap goals through a hook”.",
   "severity": "high",
   "rank": 1,
   "evidence": {
    "counts": {
     "attempts": 5,
     "failed": 2,
     "latest": "failed",
     "mixed": 0
    },
    "kb": [
     "board-requests-hidden-from-pm"
    ],
    "requests": [],
    "sprints": [],
    "squads": [],
    "tasks": [
     "pm-reads-requests-sooner",
     "cli-fixes-s12",
     "the-pm-can-miss-board-requests-the-assistant-alr",
     "board-request-assistant",
     "request-wait-causes"
    ],
    "trail": {
     "items": [
      {
       "at": "2026-11-26T22:04:30Z",
       "outcome": "failed",
       "outcome_at": "2026-11-28T01:11:43Z",
       "seq": 1,
       "task": "board-request-assistant"
      },
      {
       "at": "2026-11-27T05:05:52Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T08:40:49Z",
       "seq": 2,
       "task": "the-pm-can-miss-board-requests-the-assistant-alr"
      },
      {
       "at": "2026-11-27T18:30:08Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T21:04:28Z",
       "seq": 3,
       "task": "cli-fixes-s12"
      },
      {
       "at": "2026-11-28T22:40:57Z",
       "outcome": "unknown",
       "outcome_at": "2026-11-28T22:40:57Z",
       "seq": 4,
       "task": "pm-reads-requests-sooner"
      },
      {
       "at": "2026-11-28T23:41:31Z",
       "outcome": "failed",
       "outcome_at": "2026-11-28T23:41:31Z",
       "seq": 5,
       "task": "pm-reads-requests-sooner"
      }
     ],
     "kind": "attempts"
    },
    "triage": []
   },
   "action": {
    "detail": "Knowledge base entry board-requests-hidden-from-pm has had 5 attempts (2 failed, 2 worked); the latest failed. Read `pm kb show board-requests-hidden-from-pm` first and try a different approach.",
    "kind": "file_task",
    "label": "File a task",
    "labels": [],
    "priority": "P1",
    "title": "Find a lasting fix for: Board requests hidden from the PM by a list filter"
   },
   "followup": null
  },
  {
   "id": "came_back:header-overflow-untested-widths",
   "kind": "came_back",
   "question": "wrong",
   "sentence": "The problem “Board header overflows at widths nobody measured” has needed 10 attempts (3 failed, 1 mixed, 6 worked); the latest, on 29 Nov, worked: “View links first (nav-room.js): Board, Roadmap, Squads, plugin links and Insights keep th…”.",
   "claim": "The problem “Board header overflows at widths nobody measured” has needed 10 attempts (3 failed, 1 mixed, 6 worked)",
   "detail": "the latest, on 29 Nov, worked: “View links first (nav-room.js): Board, Roadmap, Squads, plugin links and Insights keep th…”.",
   "severity": "medium",
   "rank": 2,
   "evidence": {
    "counts": {
     "attempts": 10,
     "failed": 3,
     "latest": "worked",
     "mixed": 1
    },
    "kb": [
     "header-overflow-untested-widths"
    ],
    "requests": [],
    "sprints": [],
    "squads": [],
    "tasks": [
     "insights-link-same-rule",
     "knowledge-link-disappears-on-squads",
     "fix-s15-test-infra",
     "theme-shots-qa",
     "board-fixes-s13",
     "board-leftovers-6",
     "qa-fixes-s11-a",
     "header-tablet-widths",
     "board-leftovers-4",
     "design-touch-header",
     "kb-board-page"
    ],
    "trail": {
     "items": [
      {
       "at": "2026-11-27T01:26:27Z",
       "outcome": "failed",
       "outcome_at": "2026-11-28T01:11:43Z",
       "seq": 1,
       "task": "design-touch-header"
      },
      {
       "at": "2026-11-27T05:30:39Z",
       "outcome": "failed",
       "outcome_at": "2026-11-27T07:15:20Z",
       "seq": 2,
       "task": "board-leftovers-4"
      },
      {
       "at": "2026-11-27T06:43:49Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T15:02:20Z",
       "seq": 3,
       "task": "header-tablet-widths"
      },
      {
       "at": "2026-11-27T07:25:45Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T15:02:20Z",
       "seq": 4,
       "task": "qa-fixes-s11-a"
      },
      {
       "at": "2026-11-27T09:27:09Z",
       "outcome": "failed",
       "outcome_at": "2026-11-27T21:04:28Z",
       "seq": 5,
       "task": "board-leftovers-6"
      },
      {
       "at": "2026-11-27T20:33:26Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T22:52:45Z",
       "seq": 6,
       "task": "board-fixes-s13"
      },
      {
       "at": "2026-11-28T06:29:47Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T08:46:24Z",
       "seq": 7,
       "task": "theme-shots-qa"
      },
      {
       "at": "2026-11-28T20:22:22Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T20:22:22Z",
       "seq": 8,
       "task": "fix-s15-test-infra"
      },
      {
       "at": "2026-11-28T21:12:56Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-28T21:12:56Z",
       "seq": 9,
       "task": "knowledge-link-disappears-on-squads"
      },
      {
       "at": "2026-11-29T01:44:06Z",
       "outcome": "worked",
       "outcome_at": "2026-11-29T01:44:06Z",
       "seq": 10,
       "task": "insights-link-same-rule"
      }
     ],
     "kind": "attempts"
    },
    "triage": []
   },
   "action": {
    "kind": "ask_pm",
    "label": "Ask the PM",
    "question": "“Board header overflows at widths nobody measured” has needed 10 attempts. Is the latest fix holding, or does it need a different approach?"
   },
   "followup": null
  },
  {
   "id": "came_back:secret-masking-forms-keep-slipping",
   "kind": "came_back",
   "question": "wrong",
   "sentence": "The problem “Secret masking: QA finds new forms that slip past it, pass after pass” has needed 7 attempts (1 failed, 5 mixed, 1 worked); the latest, on 28 Nov, worked: “Round 7: mask by position. After a secret's name a value of 12+ chars is masked unless it…”.",
   "claim": "The problem “Secret masking: QA finds new forms that slip past it, pass after pass” has needed 7 attempts (1 failed, 5 mixed, 1 worked)",
   "detail": "the latest, on 28 Nov, worked: “Round 7: mask by position. After a secret's name a value of 12+ chars is masked unless it…”.",
   "severity": "medium",
   "rank": 3,
   "evidence": {
    "counts": {
     "attempts": 7,
     "failed": 1,
     "latest": "worked",
     "mixed": 5
    },
    "kb": [
     "secret-masking-forms-keep-slipping"
    ],
    "requests": [],
    "sprints": [],
    "squads": [],
    "tasks": [
     "fix-s15-masking",
     "mask-gaps-s14",
     "mask-gaps-s13",
     "mask-gaps-s12",
     "mask-gaps-s11",
     "mask-agent-text-on-board"
    ],
    "trail": {
     "items": [
      {
       "at": "2026-11-27T06:05:12Z",
       "outcome": "failed",
       "outcome_at": "2026-11-27T06:57:38Z",
       "seq": 1,
       "task": "mask-agent-text-on-board"
      },
      {
       "at": "2026-11-27T07:56:32Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T10:56:16Z",
       "seq": 2,
       "task": "mask-gaps-s11"
      },
      {
       "at": "2026-11-27T18:34:48Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T19:07:32Z",
       "seq": 3,
       "task": "mask-gaps-s12"
      },
      {
       "at": "2026-11-27T20:20:39Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T22:52:45Z",
       "seq": 4,
       "task": "mask-gaps-s13"
      },
      {
       "at": "2026-11-27T20:06:40Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T22:52:45Z",
       "seq": 5,
       "task": "mask-gaps-s13"
      },
      {
       "at": "2026-11-28T04:23:31Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-28T08:58:45Z",
       "seq": 6,
       "task": "mask-gaps-s14"
      },
      {
       "at": "2026-11-28T20:43:24Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T20:43:24Z",
       "seq": 7,
       "task": "fix-s15-masking"
      }
     ],
     "kind": "attempts"
    },
    "triage": []
   },
   "action": {
    "kind": "ask_pm",
    "label": "Ask the PM",
    "question": "“Secret masking: QA finds new forms that slip past it, pass after pass” has needed 7 attempts. Is the latest fix holding, or does it need a different approach?"
   },
   "followup": null
  },
  {
   "id": "came_back:secret-over-masking",
   "kind": "came_back",
   "question": "wrong",
   "sentence": "The problem “Secret masking destroys ordinary values (over-masking)” has needed 7 attempts (1 failed, 3 mixed, 3 worked); the latest, on 28 Nov, worked: “pm notes names it made itself (usage_mask.own) and cli._fail keeps exactly those readable…”.",
   "claim": "The problem “Secret masking destroys ordinary values (over-masking)” has needed 7 attempts (1 failed, 3 mixed, 3 worked)",
   "detail": "the latest, on 28 Nov, worked: “pm notes names it made itself (usage_mask.own) and cli._fail keeps exactly those readable…”.",
   "severity": "medium",
   "rank": 4,
   "evidence": {
    "counts": {
     "attempts": 7,
     "failed": 1,
     "latest": "worked",
     "mixed": 3
    },
    "kb": [
     "secret-over-masking"
    ],
    "requests": [],
    "sprints": [],
    "squads": [],
    "tasks": [
     "leftovers-s15-fix-round",
     "fix-s15-masking",
     "mask-gaps-s14",
     "mask-gaps-s13",
     "mask-gaps-s12",
     "mask-gaps-s11",
     "mask-agent-text-on-board"
    ],
    "trail": {
     "items": [
      {
       "at": "2026-11-27T06:05:12Z",
       "outcome": "failed",
       "outcome_at": "2026-11-27T06:57:38Z",
       "seq": 1,
       "task": "mask-agent-text-on-board"
      },
      {
       "at": "2026-11-27T07:56:32Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T10:56:16Z",
       "seq": 2,
       "task": "mask-gaps-s11"
      },
      {
       "at": "2026-11-27T18:20:40Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T19:07:32Z",
       "seq": 3,
       "task": "mask-gaps-s12"
      },
      {
       "at": "2026-11-27T20:06:40Z",
       "outcome": "mixed",
       "outcome_at": "2026-11-27T22:52:45Z",
       "seq": 4,
       "task": "mask-gaps-s13"
      },
      {
       "at": "2026-11-28T04:23:31Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T04:23:31Z",
       "seq": 5,
       "task": "mask-gaps-s14"
      },
      {
       "at": "2026-11-28T20:43:24Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T20:43:24Z",
       "seq": 6,
       "task": "fix-s15-masking"
      },
      {
       "at": "2026-11-28T20:58:20Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T20:58:20Z",
       "seq": 7,
       "task": "leftovers-s15-fix-round"
      }
     ],
     "kind": "attempts"
    },
    "triage": []
   },
   "action": {
    "kind": "ask_pm",
    "label": "Ask the PM",
    "question": "“Secret masking destroys ordinary values (over-masking)” has needed 7 attempts. Is the latest fix holding, or does it need a different approach?"
   },
   "followup": null
  },
  {
   "id": "came_back:flaky-serve-tests-port-and-identity",
   "kind": "came_back",
   "question": "wrong",
   "sentence": "The problem “pm serve tests flake under parallel load: port and process-identity races” has needed 8 attempts (1 failed, 7 worked); the latest, on 28 Nov, worked: “Fixed three flakes at the cause: feed rows drawn before the Knowledge plugin page was add…”.",
   "claim": "The problem “pm serve tests flake under parallel load: port and process-identity races” has needed 8 attempts (1 failed, 7 worked)",
   "detail": "the latest, on 28 Nov, worked: “Fixed three flakes at the cause: feed rows drawn before the Knowledge plugin page was add…”.",
   "severity": "medium",
   "rank": 5,
   "evidence": {
    "counts": {
     "attempts": 8,
     "failed": 1,
     "latest": "worked",
     "mixed": 0
    },
    "kb": [
     "flaky-serve-tests-port-and-identity"
    ],
    "requests": [],
    "sprints": [],
    "squads": [],
    "tasks": [
     "fix-s15-test-infra",
     "leftovers-s15-c",
     "flaky-serve-stale-restart",
     "merge-shows-flaky",
     "flaky-tests-2",
     "conflict-free-lists"
    ],
    "trail": {
     "items": [
      {
       "at": "2026-11-26T21:01:37Z",
       "outcome": "failed",
       "outcome_at": "2026-11-28T01:11:43Z",
       "seq": 1,
       "task": "conflict-free-lists"
      },
      {
       "at": "2026-11-27T04:38:23Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T05:57:36Z",
       "seq": 2,
       "task": "flaky-tests-2"
      },
      {
       "at": "2026-11-27T05:08:45Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T08:40:49Z",
       "seq": 3,
       "task": "merge-shows-flaky"
      },
      {
       "at": "2026-11-27T07:34:37Z",
       "outcome": "worked",
       "outcome_at": "2026-11-27T15:02:20Z",
       "seq": 4,
       "task": "flaky-serve-stale-restart"
      },
      {
       "at": "2026-11-28T03:21:32Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T03:21:32Z",
       "seq": 5,
       "task": "leftovers-s15-c"
      },
      {
       "at": "2026-11-28T03:21:34Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T03:21:34Z",
       "seq": 6,
       "task": "leftovers-s15-c"
      },
      {
       "at": "2026-11-28T03:21:35Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T03:21:35Z",
       "seq": 7,
       "task": "leftovers-s15-c"
      },
      {
       "at": "2026-11-28T20:22:22Z",
       "outcome": "worked",
       "outcome_at": "2026-11-28T20:22:22Z",
       "seq": 8,
       "task": "fix-s15-test-infra"
      }
     ],
     "kind": "attempts"
    },
    "triage": []
   },
   "action": {
    "kind": "ask_pm",
    "label": "Ask the PM",
    "question": "“pm serve tests flake under parallel load: port and process-identity races” has needed 8 attempts. Is the latest fix holding, or does it need a different approach?"
   },
   "followup": null
  }
 ]
};
