// The squads in the Squads mock (docs/design/squads.md). Four are this
// project's real squads (qa, theory, design, plugins), in the states the
// note designs for; three more (release, docs, mobile) are invented so that
// every lead state is on one page. Figures are believable, not real.
//
// Each squad is what the build's /api/squads row plus the thread brief
// would give the page (squads.md section 11, task squads-page-data):
//   lead: the server's lead state (no question: the page adds that from
//         squad-thread-data.js questionFor()), with since and why;
//   question, unread: what squad-thread-data.js gives (questionFor,
//         unreadFor);
//   sprint: the squad's tasks in the active sprint, by lane;
//   now / ready: titles of tasks in progress / ready;
//   spend: the lead's runs, summed.
window.MOCK = {
  project: "servicepm",
  sprint: "Sprint 21",
  squads: [
    {
      name: "design",
      goal: "Board design passes: one look across every surface, light and dark",
      lead: { state: "stopped", since: "2 h" },
      question: { text: "Rows or cards for the Squads list?", asked: "2 h" },
      unread: 1,
      needsYou: 1,
      sprint: { backlog: 2, progress: 0, review: 1, blocked: 0, done: 2 },
      now: [], ready: ["Squads list: rows", "Squad page head"],
      lastActive: "2 h ago",
      spend: { cost: 38.2, runs: 4, turns: 612, denials: 0 }
    },
    {
      name: "plugins",
      goal: "Plugin API and the Knowledge base plugin",
      lead: { state: "running", since: "25 min" },
      unread: 2,
      sprint: { backlog: 1, progress: 2, review: 0, blocked: 0, done: 1 },
      now: ["Plugin settings page", "Hook timeouts"], ready: [],
      lastActive: "just now",
      spend: { cost: 61.05, runs: 6, turns: 1180, denials: 1, run: 4.1, budget: 20 }
    },
    {
      name: "qa",
      goal: "Test each sprint's work from your side, at the sprint's end",
      lead: { state: "has_work", since: "2 days" },
      unread: 0,
      sprint: { backlog: 3, progress: 0, review: 0, blocked: 0, done: 0 },
      now: [], ready: ["QA pass: the board", "QA pass: the CLI", "QA pass: squads"],
      lastActive: "2 days ago",
      spend: { cost: 251.4, runs: 14, turns: 4210, denials: 2, budget: 30 }
    },
    {
      name: "release",
      goal: "Release tooling: one command cuts a version",
      lead: { state: "ended_early", since: "40 min" },
      unread: 0,
      sprint: { backlog: 1, progress: 2, review: 0, blocked: 0, done: 1 },
      now: ["Release notes from fragments", "Tag and push check"], ready: [],
      lastActive: "40 min ago",
      spend: { cost: 22.8, runs: 2, turns: 388, denials: 0 }
    },
    {
      name: "docs",
      goal: "Keep the agent reference and the storage notes true",
      lead: { state: "unknown", since: "1 min", was: "running" },
      unread: 0,
      sprint: { backlog: 0, progress: 1, review: 1, blocked: 0, done: 1 },
      now: ["Storage notes for schema v19"], ready: [],
      lastActive: "3 min ago",
      spend: { cost: 17.35, runs: 3, turns: 290, denials: 0 }
    },
    {
      name: "mobile",
      goal: "Every page works on a phone, one hand, 390 px",
      lead: { state: "not_started" },
      unread: 0,
      sprint: { backlog: 2, progress: 0, review: 0, blocked: 0, done: 0 },
      now: [], ready: ["Phone layout for Roadmap", "Phone layout for Insights"],
      lastActive: null,
      spend: null
    },
    {
      name: "theory",
      goal: "A paper on running a PM as a skill: prior work and results",
      lead: { state: "stopped", since: "2 days" },
      unread: 0,
      sprint: { backlog: 0, progress: 0, review: 0, blocked: 0, done: 0 },
      finished: "2 days ago",
      now: [], ready: [],
      lastActive: "2 days ago",
      spend: { cost: 48.9, runs: 5, turns: 930, denials: 0 }
    }
  ],
  supervisor: {
    name: "No squad",
    goal: "Tasks outside every squad, run by the PM.",
    sprint: { backlog: 3, progress: 2, review: 1, blocked: 1, done: 5 },
    needsYou: 2,
    escalations: 1
  },
  archived: [
    {
      name: "spike",
      goal: "Find out how squad leads run headless",
      archivedAgo: "3 days ago",
      now: [], ready: [],
      sprint: { backlog: 0, progress: 0, review: 0, blocked: 0, done: 0 },
      spend: { cost: 9.4, runs: 9, turns: 140, denials: 3 }
    }
  ]
};
