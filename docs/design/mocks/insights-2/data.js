// The analyst's insights for the Insights mock (docs/design/insights-2.md),
// written by hand for this mock, to the standard the analyst is held to, from
// this project's real records on 29 Nov 2026: the findings in findings-data.js
// (the engine's real output, all sprints), pm stats for Sprints 1 to 24, the QA
// reports docs/qa/sprint-9.md to sprint-15.md, the knowledge base (36 entries)
// and the repository. Every figure is cited: {{text|receipt id}} in the prose
// links the text to the receipt that holds the figure. Nothing is invented
// except what the user does in the "acted" and "dialogue" states.
// Shape (PROPOSED, design note section 8): one run
//   {run: {at, state, read}, insights: [{key, rank, headline, facts, why,
//    change, trend, actions, receipts}]}
/* eslint-disable */
var MOCK_INSIGHTS = (function () {
  var R = {
    sprints: { kind: "Sprint figures", src: "pm stats --sprint all" },
    finding: { kind: "Finding" },
    qa: { kind: "QA report" },
    kb: { kind: "Knowledge base" },
    repo: { kind: "In the code" },
    doc: { kind: "Doc" }
  };
  function r(id, type, title, where, quote, extra) {
    var o = { id: id, kind: R[type].kind, type: type, title: title, where: where || R[type].src || "", quote: quote || "" };
    for (var k in extra) o[k] = extra[k];
    return o;
  }

  var insights = [
    {
      key: "review-passes-what-qa-fails", rank: 1,
      headline: "Work passes review, then fails QA: the bugs sit outside the done definitions",
      facts: "Almost nothing is sent back at review. In Sprints 9 to 17 at most {{9%|a1}} of a sprint's tasks needed a second worker run, and {{none in Sprints 11 to 14|a1}}. Over the same sprints QA filed {{113 bugs in seven rounds|a2}}, between {{1.6 and 7.8 per 10 tasks delivered|a2}}, and the rate is not falling.",
      why: "QA's reports give the reason in nearly the same words each round: the bugs are {{“new variants or outside the done definitions”|a3}}; {{“none breaks a delivered done definition”|a4}}; {{“each done definition's own steps hold”|a5}}. Review checks what a task promised; QA tests what sits next to it: other widths, other forms, the neighbouring feature. The tests that would catch it at review already exist, {{30 QA modules with 973 tests|a6}}, but the merge check runs them {{only with CHECK_QA=1|a7}}, because the whole set is slow ({{568 s for one full check|a8}}).",
      change: "Have the merge check run the QA modules for the area a task touches (a masking task runs tests/qa/test_security_*, a header task the board sweeps), and all of tests/qa once at sprint close. The next QA round should then file fewer bugs per 10 tasks; if it does not, the done definitions themselves are too narrow.",
      trend: { type: "rows", caption: "Per 10 tasks delivered, by QA round, on one scale",
        x: ["S9", "S10", "S11", "S12", "S13", "S14", "S15–17"],
        rows: [
          { label: "Bugs QA filed", tone: "strong", values: [1.6, 1.7, 6.5, 4.4, 3.1, 7.8, 3.6] },
          { label: "Sent back at review", tone: "quiet", values: [0.3, 0.9, 0, 0, 0, 0, 0.4] }
        ], receipt: "a2" },
      actions: [
        { kind: "file_task", label: "File a task", title: "Merge check runs the QA modules for the task's area", priority: "P1", labels: ["qa", "test"],
          detail: "Map labels to tests/qa modules (masking, security: test_security_*; header, board: the board sweeps). pm merge runs them with the task's own check; tests/qa runs in full at sprint close. Done when: a masking task's merge runs test_security_s15.py, and the next QA round's bugs per 10 tasks is recorded next to this one's." }
      ],
      receipts: [
        r("a1", "sprints", "Share of tasks that needed a second worker run", null, "Sprint 9: 3.2%. Sprint 10: 8.6%. Sprints 11 to 14: 0%. Sprint 15: 3.8%. Sprint 16: 0%. Sprint 17: 8.3%."),
        r("a2", "qa", "Bugs QA filed, and tasks delivered, per round", "docs/qa/sprint-9.md to sprint-15.md", "Sprint 9: 10 of 62. Sprint 10: 6 of 35. Sprint 11: 22 of 34. Sprint 12: 19 of 43. Sprint 13: 11 of 36. Sprint 14: 18 of 23. Sprints 15 to 17: 27 of 75."),
        r("a3", "qa", "QA, Sprint 12", "docs/qa/sprint-12.md:420", "each sub-task's own steps pass and the bugs are new variants or outside the done definitions"),
        r("a4", "qa", "QA, Sprint 13", "docs/qa/sprint-13.md:250", "Bugs filed (none breaks a delivered done definition, so none P0)"),
        r("a5", "qa", "QA, Sprint 14", "docs/qa/sprint-14.md:80", "none is P0, since each done definition's own steps hold"),
        r("a6", "repo", "The QA suites", "tests/qa/", "30 modules, 973 test functions (more are generated)"),
        r("a7", "repo", "The merge check", "scripts/check.sh:5", "CHECK_QA=1 to also run the QA squad's slow tests/qa suites"),
        r("a8", "kb", "The merge check takes minutes and six run at once", "check-wall-time", "one full run at load 25-29: 568 s wall, 879 CPU-s")
      ]
    },
    {
      key: "latest-fixes-unchecked", rank: 2,
      headline: "The latest fixes are recorded as worked, but none of them has been checked yet",
      facts: "Four of the five problems in the findings below now end in “worked”. Look at when that was written: {{13 outcomes|b1}} were recorded in the same minute as the change they judge, all since 28 Nov, and 10 of them say worked. Of the {{24 outcomes observed later|b2}}, mostly by QA a round after, 9 say worked, 8 partly worked and 7 failed. {{No QA report covers Sprints 18 to 24|b3}}, where 25 tasks are done.",
      why: "An outcome written with its change is the author's own tests passing: the check that review already makes, and the one QA keeps getting past (the insight above). The one QA round that followed such a “worked” found a Sprint 14 fix that {{“now over-masks”|b4}}. Meanwhile the engine ranks a problem whose latest attempt worked below one that failed ({{its rule|b5}}), as if it were settled.",
      change: "Run QA on Sprints 18 to 24 before the next sprint starts, and have it re-test these four first: the header overflow, both masking problems and the serve-test flakes. Show an outcome recorded with its change as unchecked in the knowledge base until a later look confirms it.",
      trend: { type: "split", caption: "Outcomes of the five problems' 37 attempts, by when they were written", receipt: "b1",
        bars: [
          { label: "Observed later", parts: [["worked", 9], ["partly", 8], ["failed", 7]] },
          { label: "Same minute as the change", parts: [["worked", 10], ["partly", 1], ["failed", 1], ["none", 1]] }
        ] },
      actions: [
        { kind: "file_task", label: "File a task", title: "QA of Sprints 18 to 24, re-testing the four latest fixes first", priority: "P1", labels: ["qa"],
          detail: "Re-test first: header-overflow-untested-widths (attempts 8 to 10), secret-masking-forms-keep-slipping (7), secret-over-masking (5 to 7), flaky-serve-tests-port-and-identity (5 to 8). Record each outcome with pm kb outcome. Done when: docs/qa/sprint-18.md covers Sprints 18 to 24 and each of the four has an outcome observed by QA." }
      ],
      receipts: [
        r("b1", "finding", "The trails of the five findings below: outcomes written within a minute of their attempt", "came_back: 5 findings", "Header overflow 8, 9 and 10. Masking forms 7. Over-masking 5, 6 and 7. Serve-test flakes 5 to 8. Board requests 4 and 5. First at 28 Nov 03:21, last at 29 Nov 01:44.", { finding: "came_back:header-overflow-untested-widths" }),
        r("b2", "finding", "The same trails: outcomes observed 33 minutes to 28 hours after their attempt", "came_back: 5 findings", "Worked 9, partly worked 8, failed 7. Most cite a QA report as what was observed (the knowledge base attempts).", { finding: "came_back:secret-masking-forms-keep-slipping" }),
        r("b3", "qa", "The last QA report", "docs/qa/sprint-15.md:1", "QA report: Sprints 15, 16 and 17. Done since: Sprint 18, 18 tasks; Sprint 19, 4; Sprint 24, 3 (pm stats)."),
        r("b4", "qa", "QA, Sprints 15 to 17", "docs/qa/sprint-15.md:46", "Of Sprint 14's 18 QA bugs, all done now: 16 re-tested pass, 1 fails again in a new way (the usage-error fix now over-masks)"),
        r("b5", "doc", "How the engine ranks a problem that came back", "docs/insights.md:76", "file a task for a lasting fix; ask the PM whether it holds if the latest worked")
      ]
    },
    {
      key: "masking-by-form-never-converges", rank: 3,
      headline: "Secret masking is half of QA's bugs, and patching the reported forms has never closed it",
      facts: "In the five QA rounds since Sprint 11 the security part filed {{52 of the 97 bugs|c1}} (18, 7, 7, 9 and 11), most of them secrets in forms that slipped past the masker. Four rounds fixed the forms QA had just reported ({{mask-gaps-s11 to s14|c2}}); each passed its own cases and left {{“N of M new variants”|c3}} for the next round. The rules that widened what counts as a secret then began masking ordinary values: {{7 attempts on over-masking|c4}}, and a masked value cannot be recovered.",
      why: "The forms are a combinatorial space and each fix covered QA's sample of it. Only generators found more than QA did: the grammar test found {{three families QA had not reported|c5}}, and Sprint 15's larger generator still let {{142 of 3,924 values (3.6%)|c6}} through, so QA's verdict was {{“not converged”|c6}}. Round 7 changed the method rather than the list ({{mask by position|c7}}). That is the right kind of change, and it is one of the unchecked fixes above.",
      change: "Stop fixing masking per reported form. Make Sprint 15's generator (34,578 cases) part of the masking tests, judge round 7 by how many values it lets through, and file the next masking task only as a change of method. If values still get through, the question for you is whether masking belongs at write time at all, where a false positive destroys the value for good.",
      trend: { type: "stack", caption: "QA bugs per round: from the security part, and the rest", receipt: "c1",
        x: ["S11", "S12", "S13", "S14", "S15–17"],
        series: [{ label: "Security", tone: "strong", values: [18, 7, 7, 9, 11] }, { label: "The rest", tone: "quiet", values: [4, 12, 4, 9, 16] }] },
      actions: [
        { kind: "file_task", label: "File a task", title: "Judge masking round 7 with Sprint 15's generator", priority: "P1", labels: ["masking", "security", "qa"],
          detail: "Add QA Sprint 15's generator (docs/qa/sprint-15.md, Masking convergence) to tests/test_mask_grammar.py; run it on main. Done when: the share of values let through is recorded as an outcome of attempt 7 of secret-masking-forms-keep-slipping, and is lower than 3.6%." },
        { kind: "convention", label: "Add as a convention", title: "Three partial fixes in a row: change the method, not the list",
          detail: "When a knowledge base problem's last three outcomes are 'partly worked', the next task for it must name the method it changes. Saved as a convention entry; briefs include it." }
      ],
      receipts: [
        r("c1", "qa", "Bugs per round, and how many came from the security part", "docs/qa/sprint-11.md:73 to sprint-15.md:44", "Sprint 11: 22 (18 security). Sprint 12: 19 (7). Sprint 13: 11 (7). Sprint 14: 18 (9). Sprints 15 to 17: 27 (11)."),
        r("c2", "kb", "Secret masking: QA finds new forms that slip past it", "secret-masking-forms-keep-slipping, attempts 2, 3, 4 and 6", "Close each of the 18 Sprint 11 bugs where it was found. / Close the 7 Sprint 12 bugs. / Close the 7 Sprint 13 bugs.", { finding: "came_back:secret-masking-forms-keep-slipping" }),
        r("c3", "kb", "Attempt 4, as QA observed it", "secret-masking-forms-keep-slipping, attempt 4", "each passes, mostly 'N of M new variants' (URL passwords 5 of 8); the failed variants are new bugs"),
        r("c4", "kb", "Secret masking destroys ordinary values", "secret-over-masking", "7 attempts (1 failed, 3 partly, 3 worked). Masking happens at write time, so a false positive loses the value for good.", { finding: "came_back:secret-over-masking" }),
        r("c5", "kb", "Attempt 5: the generated grammar test", "secret-masking-forms-keep-slipping, attempt 5", "As a finder it worked: three families QA had not reported"),
        r("c6", "qa", "QA, Sprints 15 to 17: Masking convergence", "docs/qa/sprint-15.md:226", "Verdict: not converged … keeps 142 of 3,924 values (3.6 %) in task text"),
        r("c7", "finding", "The latest attempt, 28 Nov", "came_back:secret-masking-forms-keep-slipping", "Round 7: mask by position. After a secret's name a value of 12+ chars is masked unless it…", { finding: "came_back:secret-masking-forms-keep-slipping" })
      ]
    },
    {
      key: "pm-signals-unread", rank: 4,
      headline: "Signals meant for the PM keep being written where the PM does not read",
      facts: "The problem {{“Board requests hidden from the PM”|e1}} has needed 5 attempts, and the latest, on 28 Nov, failed. The same day {{three more signals|e2}} were produced and never read: requests_waiting buried in pm status output, an approved roadmap goal that pm request wait could not see, a needs_pm line hidden by a wrapper's one-line summary. Board requests waited a {{median of 17 minutes|e3}} for the PM, 14 of 18 over 10 minutes.",
      why: "Each fix added the signal to something the PM might read (a status, a list flag, a field, a hook), and its test checked that the signal was written. The PM is an agent: it reads when it is woken, and mostly what its commands print first. The {{request-wait spike|e3}} found the same for the waits.",
      change: "Test every signal for the PM from the reader's side: a fake PM session, as {{tests/fake_owner.py|e4}} is for the product owner, runs the PM's loop, and the test passes only if the request shows in what it read and in its next command. Then measure the next ten requests, as the spike planned: median under 2 minutes.",
      trend: null,
      actions: [
        { kind: "file_task", label: "File a task", title: "Reader-side tests for signals to the PM", priority: "P1", labels: ["pm", "requests", "test"],
          detail: "A fake PM host (like tests/fake_owner.py) runs the skill's loop against a temp board. Done when: a request, an approved roadmap goal and a needs_pm lead line each appear in the fake PM's transcript and its next command, in one test each." }
      ],
      receipts: [
        r("e1", "finding", "Board requests hidden from the PM by a list filter", "came_back:board-requests-hidden-from-pm", "5 attempts (2 failed, 2 worked); the latest, on 28 Nov, failed: “pm request wait and needs_pm were meant to cover approved roadmap goals through a hook”.", { finding: "came_back:board-requests-hidden-from-pm" }),
        r("e2", "kb", "A nudge that exists but does not reach its reader", "nudge-must-be-tested-from-the-reader", "Three times on 2026-11-28 a signal was produced and never read … Test delivery from the reader's side."),
        r("e3", "doc", "Spike: why do board requests wait so long for the PM?", "docs/request-wait-spike.md", "Median wait 17 min. Waits over 10 min: 14 of 18. Cause 1: the PM looks only when a worker lands. Cause 2: a check that does not show the request."),
        r("e4", "repo", "The product owner's fake host", "tests/fake_owner.py", "plays the owner without a model")
      ]
    },
    {
      key: "merge-conflicts-flat", rank: 5,
      headline: "Four in ten merges still need a conflict resolved by hand, after three fixes",
      facts: "Each fix for conflicts between parallel branches removed one shared list, and the conflicts moved to the next. The share of merges resolved by hand stayed where it was: {{54 of 127|d1}} before conflict-free-lists, {{105 of 247|d1}} after it (README.md in 87), {{15 of 35|d1}} after the README split (README_AGENTS.md in 14). A hand resolution has broken the stylesheet before: {{four @media blocks lost their closing brace|d2}}.",
      why: "What worked was removing a list outright: CHANGELOG conflicts went from {{40 to 2|d1}} once entries became files in changes/. README_AGENTS.md is the last list every task appends to, and {{CONTRIBUTING.md|d3}} still treats it as shared. This problem is not among the findings below: the engine shows at most five per question.",
      change: "Build README_AGENTS.md's rows from per-feature fragments, as changes/ does for the changelog, then count the hand-resolved merges again over the next 35.",
      trend: { type: "bars", caption: "Merges resolved by hand, before and after each fix", receipt: "d1",
        x: ["Before conflict-free-lists", "After it", "After the README split"], values: [42.5, 42.5, 42.9], unit: "%", n: [127, 247, 35] },
      actions: [
        { kind: "file_task", label: "File a task", title: "README_AGENTS.md rows from per-feature fragments", priority: "P2", labels: ["docs", "merge"],
          detail: "Rows live in one file per feature and README_AGENTS.md is generated, as changes/ is for the changelog. Done when: two branches that each add a row merge without a conflict (tests/test_parallel_features.py)." }
      ],
      receipts: [
        r("d1", "kb", "Parallel branches conflict on shared lists", "merge-conflicts-on-shared-lists", "before 128c240, 54 of 127 merges (CHANGELOG 40, README 27); 128c240..5a08ea7, 105 of 247 (README 87, CHANGELOG 2…); since 5a08ea7, 15 of 35, 14 touching README_AGENTS.md. Counted with git show --cc."),
        r("d2", "kb", "The same entry", "merge-conflicts-on-shared-lists", "6fef895: four @media blocks lost their closing brace in earlier resolutions"),
        r("d3", "doc", "Adding a feature without touching shared files", "CONTRIBUTING.md", "README rows in sorted position inside your area's section")
      ]
    }
  ];

  return {
    run: { at: "29 Nov at 02:15", read: "24 sprints, 7 QA reports, 36 knowledge base entries and the 5 findings below" },
    insights: insights,
    // State 4: what the user did. 1 filed, 3 a convention added, 4 marked wrong, 5 dismissed.
    acted: {
      "review-passes-what-qa-fails": { done: "task", slug: "merge-runs-area-qa", status: "backlog", on: "29 Nov" },
      "masking-by-form-never-converges": { done: "convention", slug: "conv-change-method-after-three-partials", on: "29 Nov" },
      "pm-signals-unread": { wrong: "pm-reads-requests-sooner merged after this run: the last six requests got a reply within 2 minutes. The waits are fixed; the reader-side test is still worth having, but not as the PM's problem.", on: "29 Nov", kb: "analyst-corrections" },
      "merge-conflicts-flat": { dismissed: "Not now: a README_AGENTS conflict takes a minute to resolve. Raise it again if one breaks something.", on: "29 Nov" }
    },
    // State 5: a short dialogue on insight 2.
    dialogue: {
      key: "latest-fixes-unchecked",
      thread: [
        { who: "you", at: "29 Nov at 08:02", text: "Which of the four should QA re-test first?" },
        { who: "analyst", at: "29 Nov at 08:03", text: "Secret masking. It is the only one where QA's last round contradicted a fix already recorded as worked {{(sprint-15.md:46)|b4}}, and QA's generator from that round can be run against round 7 without writing new tests {{(sprint-15.md:226)|c6}}. The header next: the latest of its 10 attempts, {{insights-link-same-rule|b1}}, was recorded 31 minutes before this run." }
      ]
    }
  };
})();
