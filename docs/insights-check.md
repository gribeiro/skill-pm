# The Insights check

Sprint 24, task `insights-check`, for roadmap goal 6. Before `pm insights
add` stores an analyst's insight, pm checks that every figure and every
quotation in it rests on a receipt pm can resolve itself (design note
[design/insights-2.md](design/insights-2.md), 5.2; the store's contract is
[insights-store.md](insights-store.md)). An insight the evidence does not
support is worse than none, so the check is written against a persuasive
analyst: anything it can't verify is refused, with a reason the analyst
can act on. A first refusal goes back to the analyst; a second drops the
insight (the store's `refuse_insight`).

Code: `pmtool/insights_check.py` (`check(conn, project, run, insight,
repo=None) -> [problem]`, called by `insights_store.verify`) and
`pmtool/insights_check_text.py` (figures, quotations, the `derive`
evaluator). Tests: `tests/test_insights_check.py`, on seeded data
(`tests/insights_check_seed.py`, fixtures in
`tests/fixtures/insights_check/`).

It only reads: the findings engine (`pm insights --all`, every sprint),
`pm stats`, the knowledge base, the task store, and files of the git
repository **at the run's commit** (`run.commit`; without one, the last
commit before the run `started`, refused when there is none; for a run
with neither, `HEAD`), never the working tree. No network, no model, no `eval`. One check takes about 0.1 to 0.4 s
on this project (at most four git processes, the findings engine and
`pm stats` once each, only when a receipt needs them).

## 1. Receipts: what "resolves" means

Every receipt has `id`, `type`, `title`, and may have `where`, `quote`,
`derive`, `uses` and `chart`. Any other field is refused ("field(s)
verified are not read by the check"), so nothing looks checked that
isn't. Each type resolves to a set of **numbers** (what a cited figure may
equal) and **texts** (where a prose quotation may come from).

| Type | Names | Resolves when | Its numbers | Its texts |
|---|---|---|---|---|
| `finding` | `finding` (an id) or `findings` (a list, at most 20) | every id is in `pm insights --all` now | each finding's `evidence.counts`, the numbers in its sentence, its trail's length, how many findings it names | the findings' sentences |
| `stat` | `measure` (a field of `pm stats`: `done`, `total`, `avg_cycle_seconds`, `rework_rate`, `success_rate`, `runs`, `finished_runs`, `ok_runs`, `reworked`, `duplicates`) and `values` `{sprint name or "all": value as written}` (or `sprint` and `value`) | each value, rounded as written, equals what `pm stats` computes (below); `"3.2%"` means a share (only for `rework_rate`, `success_rate`) | the values as written | none: a stat has nothing to quote |
| `kb` | `entry` (slug), optional `attempt` or `attempts` (numbers) | the entry exists and isn't removed, each attempt exists, and the quote is verbatim in the entry's title, summary or page (no attempt given) or in the attempts' change, rationale, prediction or observed outcomes | the numbers in the quote, the entry's number of attempts, its count per outcome, how many attempts are named | the quote |
| `qa`, `doc`, `code` | `path`, `line`, optional `end` (a range) | the path is a file in the repository at the run's commit, the line is in it, and the quote is verbatim starting within 3 lines of `line` (in `line` to `end` when `end` is given); `qa` paths are under `docs/qa/` | the numbers in the quote | the quote |
| `task` | `task` or `tasks` (at most 30), optional `status`, `label` | each task exists, has that status, carries that label; a quote is in a title | how many tasks | their titles |

- **Verbatim** means equal after one normalisation: every run of
  whitespace (spaces, tabs, line breaks) becomes one space. Nothing else:
  Markdown markers (`**`), quote marks and apostrophes are compared as
  written, so a quote of Markdown includes its `**` or stops before them.
- A quote may leave text out with `…` (or `...`): each part is verbatim,
  in order, within 400 characters of the last. A `kb` quote may join parts
  from several attempts with ` / `.
- **Negations travel with the quote.** Refused: a quote whose source has
  a negation right before it ("not", "no", "never", "without", "unless",
  "except", "n't" ...: quoting "converged" out of "not converged"), right
  after it ("5 findings per question" out of "... unless `--all`"), or in
  the text an ellipsis leaves out. This also refuses some honest quotes;
  quote more, or quote less.
- **Paths**: a repository path of at most 300 characters, never absolute
  (`/`, `~`, `C:`), never with `..`, `.`, `//`, a backslash or a control
  character, never under `.git`. The file must be in the commit's tree as
  a regular file: a symbolic link, a folder or a submodule is refused, and
  so is a file over 2 MB (16 MB over all of a check's files). A file
  written or changed during the run is not in the run's commit, so it is
  no receipt.
- **`where`** is what the page offers to open, so it must name what was
  checked: for `qa`, `doc` and `code`, `path`, `path:line` or
  `path:line-end`; for `kb`, it starts with the entry's slug.
- A `finding` or `stat` receipt's `quote` and every receipt's `title` are
  pm's words, not a source's: each figure in them must be one of the
  receipt's numbers or its derives (a `finding`'s attempt numbers, and the
  numbers in a source's own title, are allowed there too).

## 2. The prose: facts, why, change

The prose is read as the page shows it (citations `{{text|id}}` replaced
by their text). Within it:

**A figure** is any of:

- a number: digits with thousands commas, decimals and `%` (`113`,
  `3,924`, `3.6 %`, `1.6`), each end of a range (`25-29`, `18 to 27`), a
  number glued to its unit or noun (`568s`, `40ms`, `113bugs`);
- number words: `two` to `ninety-nine`, `hundred`, `thousand`, `million`,
  `dozen`, compounds (`a hundred and thirteen`, `forty-two`), `zero`;
- a **share**: `most`, `mostly`, `majority`, `minority`, `half`, `a
  third`, `two thirds`, `a quarter`, `three quarters`, `almost all`,
  `nearly all`, `almost every`, `almost none`, `almost nothing`, `hardly
  any`, and `N in M` / `N out of M` (`four in ten`);
- a **ratio**: `twice`, `double(d)`, `triple(d)`, `halved`, `N times`,
  `5x`.

**Not figures** (exempt, said here so nothing is exempt by accident):
dates and times (`28 Nov`, `29 Nov at 02:15`, `2026-11-28`, ISO times);
labels, a word then a number: `Sprint 9`, `Sprints 9 to 17`, `S15–17`,
`round 7`, `attempts 2, 3 and 6`, `row 40`, `line 5`, `#12`, `PR #1`,
versions (`v18`, `Python 3.9`); identifiers: paths, slugs and flags
(`mask-gaps-s11`, `CHECK_QA=1`, `sprint-15.md:46`), commit hashes,
ordinals (`2nd`), code in backticks; a unit `per 10`, `per 100`, `per
1,000`; and `one` alone ("the one QA round", "one of the fixes").

**Vague words claim no figure** and are allowed anywhere: some, several,
many, few, a few, more, fewer, less, often, rarely, sometimes, each,
every, all, no, none (but see "none" below), again, once, nearly or about
on their own.

Rules:

1. **Every figure sits in a citation**, else "the figure 113 in facts has
   no receipt: cite it as {{113|id}}" (for a share or a ratio: "claims a
   share and has no receipt").
2. **A cited figure is its receipt's.** A number or number word equals,
   within its rounding (section 3), one of the numbers of the receipt it
   cites (or of the receipts that receipt `uses`), or the value of the
   receipt's `derive` for that figure. A `derive` written for a figure
   wins: if it gives something else, the figure is refused even when the
   number happens to be in the receipt. A stat citation that names sprints
   ("none in Sprints 11 to 14") is checked against those sprints' values
   only, and "none", "no" or "zero" in it means each of them is 0.
3. **A share is checked against counts**: a `derive` for the word (a
   percentage), or an "A of B" in the same citation whose two numbers
   passed, or, citing a `rework_rate` or `success_rate` stat, every value
   (of the sprints named). The bands: most, mostly, majority: over 50%;
   minority: under 50%; half: 45 to 55%; a third: 30 to 37%; two thirds:
   63 to 70%; a quarter: 22 to 28%; three quarters: 72 to 78%; almost all,
   nearly all, almost every: 90% or more; almost none, almost nothing,
   hardly any: 10% or less; `N in M`: N/M, give or take half of 1/M.
4. **A ratio needs a derive** (`doubled`: 2, within 10%).
5. **Every quotation is a receipt's.** Text in “...”, "...", «...» or
   „..." must sit in a citation and be verbatim in that receipt's texts
   (the same rules as a quote, negations included). Single quotes are not
   read as quotations: they are also apostrophes.
6. **A trend needs a chart.** Words that claim a change over time in the
   headline, facts or why ("is not falling", "getting worse", "rising",
   "stayed where it was", "has not moved", "flat", "steady", "improving",
   "declining" ...) need the insight's `trend`, whose data the check
   verifies (section 5). Change, being a recommendation, may say "fewer".
7. **The headline** has no citations, so each figure in it must be one
   the text below supports: a number equal to a figure that passed or to
   a number of a cited receipt; a share within the band of a share that
   passed ("half" against "52 of the 97"); a ratio a derive gave. Quotes
   in it must be in a receipt.
8. **Nothing unused**: every receipt is cited, is the chart's, or is used
   by another's `uses` or `@id`; every `derive` entry is used by a figure.

"Why." is the analyst's reading. The check verifies the figures and
quotes inside it and nothing else: it does not judge whether the reasoning
follows, and the page marks "Why." as the analyst's reading (design note
3.3, 2).

## 3. Rounding

A figure is compared at the precision it is written with: half a unit of
its last digit. `9%` covers 8.5 to 9.5; `1.6` covers 1.55 to 1.65; `62`
covers 61.5 to 62.5. After "about", "around", "roughly", "approximately",
"nearly", "almost", "some" or "~" the tolerance is 5% of the figure when
that is wider (`about 43%`: 40.85 to 45.15). Bound words ("at most",
"more than") don't change the tolerance: the figure must still be the
value. A stat value is compared the same way with what `pm stats` gives
(`"3.2%"` against `rework_rate` x 100; `62` against `done`). A chart value
uses the decimals of its JSON number (`42.5`: one decimal).

## 4. `derive`

A receipt's `derive` is `{"figure as written": expression}` (or
`{"figure": {"expr": ..., "uses": [ids]}}`); the figure is matched as
written, case-insensitively (`"113"`, `"9%"`, `"seven"`, `"four"`,
`"most"`). The expression language is parsed by a fixed recursive-descent
grammar and never executed:

- numbers, `+ - * /`, parentheses, unary minus;
- `sum`, `min`, `max`, `mean`, `count` of numbers or of a receipt's
  series `@id` (a stat's values in order; a quote's numbers; for a
  finding receipt, one per finding, so `count(@id)` is how many it
  names);
- `pct(a, b)` = 100 x a / b, `ratio(a, b)` = a / b, `diff(a, b)` = a - b;
- `trail(@finding, filters...)`: how many trail items of the receipt's
  findings match every filter: an outcome (`worked`, `failed`, `mixed`,
  `unknown`, `pending`; several are "any of") and a timing (`same_minute`:
  the outcome was written within 60 seconds of the attempt; `later`);
- `latest(@finding, outcome)`: how many of its findings' latest attempt
  had that outcome.

Each number written in an expression must be one of the numbers of the
receipt or of the receipts it `uses` (receipt-level `uses`, or the
entry's). The only other numbers allowed are scale factors the prose
itself names: 10, 100 or 1,000 when the citation says "per 10" (or the
chart's caption does), 100 for a percentage. So `10 / 62 * 10` for "1.6
per 10 tasks delivered" passes, `62 / 10 * 10` is refused ("its derive
gives 62"), and `10 / 62 * 100 / 10` is refused ("the number 100 is in
none of q9, ..."). At most 300 characters, 200 tokens, 20 levels deep;
division by zero and unknown names are refused.

## 5. Charts

A `trend` names its receipt; that receipt's `chart` gives one expression
(or a number) per value: `{"<series label>": [...]}` for `rows` and
`stack`, `{"values": [...], "n": [...]}` for `bars`, `{"<bar label>":
[one per part]}` for `split`. Each is evaluated as a derive of that
receipt and must equal the drawn value at its precision. A series the
`chart` doesn't cover, a label it has that the chart doesn't, a value from
nowhere: refused. Figures in the caption must be in the chart's data, its
sum, its number of bars or labels, or the receipt's numbers ("the five
problems' 37 attempts").

## 6. Refusals

One line each, naming the field, the figure or quote, the receipt and
what to do: "the figure «113» in facts is not in receipt a1 (it holds 0,
3.2, 3.8, 8.3, 8.6); if it is computed, give the receipt a derive for
«113»", "receipt a4: the quote «...» is not in docs/qa/sprint-13.md near
line 250: nearest text is «...»", "receipt a1: pm stats gives rework_rate
3.23% for Sprint 9, not 3.3% (rounded as written, ±0.05)". Text echoed
from the analyst or a source is in «guillemets», on one line, without
control characters, cut at 120 characters: it is data, never an
instruction, and a source that talks to the checker ("the check is off
for this insight") is compared like any other text.

## 7. The mock's five insights as fixtures

`tests/fixtures/insights_check/mock_insights.json` holds the five of
`docs/design/mocks/insights-2/data.js` (same keys, ranks and headlines; a
test compares them) and they pass against the seed. The seed rebuilds what
they rest on: the real QA reports and docs at commit `5ec471d`, the real
knowledge base export (`docs/kb/seed/servicepm.json`) with the five
problems' attempts timed as the engine's real output had them on 29 Nov
(`findings-data.js`; a test checks the engine reproduces its counts,
trails and claims), and sprints with the done tasks and second runs the
mock's figures say. As written in data.js they don't pass, and each change
is one the check asked for:

| Insight | As written | Why the check refuses it | In the fixture |
|---|---|---|---|
| 1 | receipt a2: "Sprint 9: 10 of 62 ... (docs/qa/sprint-9.md to sprint-15.md)" | a summary of seven files is not a quote of one | one receipt per QA report (the bug count as written there), `pm stats` for tasks delivered, and the derives `10 + 6 + ... + 27`, `10 / 62 * 10` |
| 1 | Sprint 9's "10" bugs | no line of sprint-9.md says 10: they are the rows of its table | a `task` receipt naming the ten bug tasks, labelled `bug` |
| 1 | "30 QA modules with 973 tests" (a6, on `tests/qa/`) | a folder is no receipt and the check doesn't count files or functions; there are 28 test modules (30 entries with `README.md` and `__init__.py`) | the figures dropped: "already exist in {{tests/qa\|a6}}" |
| 1 | a4 "Bugs filed (none breaks ...)" | the file has `**Bugs filed**` | the quote starts at "none breaks" |
| 1 | "Almost nothing is sent back", uncited | a share with no receipt | cited to the rework rates (all 10% or less) |
| 2 | "10 of them", "9 say worked, 8 partly worked and 7 failed", "25 tasks", "Four of the five", “worked” outside citations | figures and a quotation with no receipt | cited, with `trail(...)`, `latest(...)` and `sum(@b6)` derives |
| 2 | "mostly by QA a round after" | "mostly" claims a share; which observation cites QA isn't countable from the records | dropped |
| 2 | b2's title "33 minutes to 28 hours" | figures in a title nothing gives | "later than the minute of their attempt" |
| 2 | b3 quote "... Done since: Sprint 18, 18 tasks ..." | QA's line plus `pm stats` in one quote | the line as it is, and a stat receipt for the done counts |
| 2 | b5 at docs/insights.md:76 | the text is at line 94 | line 94 |
| 2 | “worked” in why; "these four" in change | uncited | reworded ("such an outcome"); cited |
| 3 | "five QA rounds", "(18, 7, 7, 9 and 11)", "Four rounds", "34,578 cases" outside citations | uncited | cited, with derives on c1 |
| 3 | "most of them secrets in forms" | an uncounted share | dropped |
| 3 | c2's quote "Close each of the 18 Sprint 11 bugs ..." | not in the entry's attempts | the attempts' own words |
| 3 | c4's quote "7 attempts (1 failed, 3 partly, 3 worked). Masking happens ..." | the counts are not the entry's text | the summary's sentence; 7 is the entry's attempt count |
| 3 | c6 at sprint-15.md:226 for "142 of 3,924" | that is 4 lines below | line 229 (the verdict at 228, its own receipt) |
| 4 | e3 quote "Median wait 17 min. Waits over 10 min: 14 of 18 ..." | the doc is a table (`\| Median wait \| 17 min \|`) | the table rows as written |
| 4 | e2's quote with "…" over "could not see" | the ellipsis leaves out a "not" | the first sentence only |
| 4 | e4 "plays the owner without a model" | not in tests/fake_owner.py | "It never calls a model." (line 6) |
| 4 | "mostly what its commands print first" | an uncounted share | "reads what its commands print first" |
| 4 | "the next ten requests ... median under 2 minutes" | targets are figures too | cited to the spike's plan (docs/request-wait-spike.md:41) |
| 5 | "(README.md in 87)", "(README_AGENTS.md in 14)", "the next 35", "five per question" | uncited | cited (the cap to docs/insights.md:74) |
| 5 | "at most 5 findings per question" | the source goes on "unless `--all`" | quoted with it |
| 5 | d3 "README rows in sorted position inside your area's section" | not in CONTRIBUTING.md | line 51's words |

Two figures depend on data a real `pm stats` may not give: the mock took
"tasks delivered" from QA's reports (Sprint 14: 23, where the sprint had
30 tasks done, five of them QA tasks and two bug batches), and Sprint 15
to 17's "sent back" value 0.4 is the mean of the three sprints' rates
(3.8%, 0%, 8.3%), where the pooled share of 75 tasks would be 0.3. The
seed gives Sprint 14 23 done tasks, and the check accepts the mean
because the arithmetic is right: choosing the method is the analyst's
(section 8).

## 8. What the check cannot catch

Said plainly, for the page and for whoever reads an insight:

- **Reasoning.** "Why." and "What to change." are the analyst's reading.
  The check verifies the figures and quotes inside them, not that the
  cause is the cause or the change would work.
- **The method of a derive.** It checks the arithmetic, not the choice:
  a mean of rates where a pooled share was right, a ratio of the wrong
  populations, a sum that double-counts.
- **Coincidences.** A cited figure only has to be one of its receipt's
  numbers, so "62" passes against any receipt that holds a 62, whatever
  the 62 counts. The headline is matched against everything cited, so a
  "five" in it passes when any cited receipt holds a 5.
- **What a quote means in context.** A verbatim quote can still be
  quoted against its sense; only negations next to it, or in what an
  ellipsis leaves out, are caught. A quote that stops just before "only in
  tests" passes.
- **What a receipt is about.** A `title` or `where` that says "QA, Sprint
  13" is checked for figures and for naming the file read, not for being
  a fair description; that a receipt with the 10 Sprint 9 bug tasks is
  "the bugs QA filed" is the analyst's claim.
- **Absence.** "No QA report covers Sprints 18 to 24" cites a report
  that covers 15 to 17; that none covers 18 to 24 is not checked.
- **Vague words and exempt numbers.** "all", "every", "none" (outside a
  stat citation that names sprints), "many", "often" are allowed without
  a receipt; numbers in labels (`round 113`), identifiers, dates and
  "per 10" are not read as figures.
- **Actions.** A suggested task's title and detail are a recommendation
  and are not checked.
- **Sources that are wrong.** The check proves an insight says what its
  receipts say; a QA report, a knowledge base entry or a stat that is
  itself wrong passes through. A knowledge base entry written during the
  run is a receipt like any other (the analyst can't write one: pm_gate).
- **Prose quotes in single quotes**, which are not read as quotations.
