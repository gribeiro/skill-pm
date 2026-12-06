# Screenshots sprint QA

Main tested at `bae45380171ca0478bea12adb37860d160780783`. The QA branch
started at the same commit, which contains all eleven listed delivery merges.
The pass used a temporary home and database, ephemeral loopback ports,
and headless Chrome through the CDP client in `scripts/board_shots.py`.
A test double at the request assistant's launch boundary captured the
resume prompt.

## Results per delivered task

| Delivery | Verdict | Evidence |
| --- | --- | --- |
| `shots-spike` | Pass | Read the [write-up](../spikes/needs-you-images.md). It recommends home storage and ownership, cleanup and limits, an access-controlled board API, and absolute file paths for readers. Sections 5–7 and 10 spell out the next tasks' API and CLI shapes. The source document is available in git. |
| `shots-store-api` | Pass | HTTP accepted PNG, JPEG, WebP and GIF. Tested 8 MiB, 16,384 pixels, 40 megapixels, six files, and 512 MiB at and over the boundary. Refused empty, cut-short, HTML, HEIC and SVG bytes. Verified login, write token, ETag, draft deletion, and task deletion. The row and access disappear immediately. The documented sweep reclaims the file after its grace period, verified with `pm gc --apply` after aging the disposable file. [Storage](../storage.md) describes both stages. |
| `shots-on-task-answers` | Pass | Pasted an actual clipboard PNG, dropped a local file, chose a file through Chrome's chooser and held the upload to see Send disabled. Three live polls kept the choice, text and IDs. The receipt counted three images and Undo restored all three in order. A real `pm task answer --image` delivered the file. |
| `shots-delivery` | Pass | Ran `pm task answers --no-mark` as PM and `pm squad thread layout --no-mark` as the lead, in text and JSON. The PM's fence held an absolute path, JSON had `images` and `question_images`, and a missing file was reported with exit 0. The lead's answer message held both paths. The PM skill and README_AGENTS.md say to open the paths with a file-reading tool. |
| `shots-on-questions` | Pass | Real `pm task ask`, `pm squad ask` and `pm request ask` accepted PNGs and returned their copied paths. Each refused an outside path, symlinks to outside and home, a direct home path, a FIFO, HTML named .png, SVG and a seventh image. Refusal left no question. Chrome kept each thumbnail through a live poll and opened the full-size task image in its own tab. |
| `shots-on-squad-and-request-answers` | Pass | Both Chrome forms sent two images. The lead read the paths from the thread and the request JSON listed the same image IDs. The captured assistant resume prompt named both paths. The setup row offers a terminal command, has no image form, and refuses a submitted answer. |
| `shots-docs-and-browser-check` | Pass in this rerun | README, API reference, generated reference and contrast checks passed. The current evidence is below. The delivery merge changed the docs and did not contain the original worker's screenshot report, so its historical evidence could not be checked from git. |
| `needs-focus-after-send-and-undo` | Pass | Keyboard Send at 1440 px focused the receipt's Undo. Space activated Undo and focused the restored question row. Each focus target survived a subsequent poll. |
| `phone-fab-covers-needs-form` | Pass | At 390 px in both modes, scrolled the controls, image tiles and Needs you rows to the bottom edge. The visible Ask the PM button did not intersect them. It stepped aside when Send answer reached the edge. |
| `needs-images-stale-limit-message` | Pass | A batch of eight with HTML named .png last kept six and reported both skipped files, including the wrong type. Sending Keep it with the drafts showed “Keep it” sends nothing, so it takes no images, and the earlier limit text cleared. |
| `run-tests-jobs-with-named-modules` | Pass | Ran `test_stylesheet_numbers test_sprint_names_in_messages --jobs 2` and confirmed the runner reports two jobs. The named guard run separately reported 44 worker processes scheduled across two jobs. With `--serial` it explicitly says `--serial was given, so --jobs 2 is not used`. Both exited 0. |

[Uncovered paths by merge](screenshots-paths.md) lists the first-parent
diff of each supplied merge, 123 delivery/path pairs. The task brief
lists 255 path entries, of which it supplies the first 12. The recorded
merge ranges were unavailable in the disposable database, so the table
uses the given commits and their first parents.

## Checks

| Checklist | Outcome |
| --- | --- |
| Delivered tasks | Eleven rows above, tested against the stated main SHA. |
| Project test command | The full project run is left to landing. The brief selected a targeted sprint pass. |
| User flows | Chrome at 390, 1024 and 1440 px, light and dark, on the board and the relevant squad surfaces. CLI and HTTP ran in temporary homes. |
| Regression | New targeted test module under `tests/qa/`. The registered historical suites were outside the supplied selection. |
| Bug handoff | See “Bugs to file.” No task-store entries were created. |
| Standing checklist | The existing checklist covered the needed steps. Its full-regression instructions were superseded by the targeted brief for this run. |
| Masking | Existing contract module ran once with the guard list. |

The docs checks passed. `python3 scripts/changelog.py check` reported 10
fragments on main and 11 with this QA note. `python3 scripts/reference.py
--check` reported 115 fragments and 691 entries. `python3 scripts/contrast_check.py`
checked 24,200 pairs across 22 themes, with zero under threshold.

```sh
python3 scripts/run_tests.py --jobs 2 test_agent_guard test_ps_callers test_readme test_reference_merge test_board_core_split test_parallel_features test_server_static test_board_phone test_stylesheet_numbers test_release test_agent_text_quoted test_sprint_names_in_messages test_cli_index test_routes test_readme_api test_masking_contract
```

The guard command ran 243 tests with two jobs and exited 0. The docs-only
rerun, `python3 scripts/run_tests.py test_readme test_readme_api`, ran 20
tests and exited 0. The delivery verdicts use the independent checks
below.

```sh
PM_BROWSER_TESTS=1 PM_SHOTS_DIR=DIR python3 scripts/run_tests.py -v qa.test_screenshots
```

Eight tests passed in 231.0 seconds, exit 0. The initial rerun exposed a
fixture error in project discovery for the worktree-path check. Using the
checkout's project name in the disposable database resolved it.
Re-ran `qa.test_screenshots.ScreenshotsChrome.test_3_squad_request_delivery_and_read_only_setup`
with the same runner after adjusting the setup screenshot framing. One
test passed in 17.7 seconds, exit 0.

## Browser evidence

| Surface or form | 390 px | 1024 px | 1440 px |
| --- | --- | --- | --- |
| Task question with images | [Light](shots/screenshots/question-task-390-light.png) · [Dark](shots/screenshots/question-task-390-dark.png) | [Light](shots/screenshots/question-task-1024-light.png) · [Dark](shots/screenshots/question-task-1024-dark.png) | [Light](shots/screenshots/question-task-1440-light.png) · [Dark](shots/screenshots/question-task-1440-dark.png) |
| Squad question with images | [Light](shots/screenshots/question-squad-390-light.png) · [Dark](shots/screenshots/question-squad-390-dark.png) | [Light](shots/screenshots/question-squad-1024-light.png) · [Dark](shots/screenshots/question-squad-1024-dark.png) | [Light](shots/screenshots/question-squad-1440-light.png) · [Dark](shots/screenshots/question-squad-1440-dark.png) |
| Request question with images | [Light](shots/screenshots/question-request-390-light.png) · [Dark](shots/screenshots/question-request-390-dark.png) | [Light](shots/screenshots/question-request-1024-light.png) · [Dark](shots/screenshots/question-request-1024-dark.png) | [Light](shots/screenshots/question-request-1440-light.png) · [Dark](shots/screenshots/question-request-1440-dark.png) |
| Review answer draft | [Light](shots/screenshots/answer-review-390-light.png) · [Dark](shots/screenshots/answer-review-390-dark.png) | [Light](shots/screenshots/answer-review-1024-light.png) · [Dark](shots/screenshots/answer-review-1024-dark.png) | [Light](shots/screenshots/answer-review-1440-light.png) · [Dark](shots/screenshots/answer-review-1440-dark.png) |
| Blocked answer draft | [Light](shots/screenshots/answer-blocked-390-light.png) · [Dark](shots/screenshots/answer-blocked-390-dark.png) | [Light](shots/screenshots/answer-blocked-1024-light.png) · [Dark](shots/screenshots/answer-blocked-1024-dark.png) | [Light](shots/screenshots/answer-blocked-1440-light.png) · [Dark](shots/screenshots/answer-blocked-1440-dark.png) |
| Escalation answer draft | [Light](shots/screenshots/answer-escalation-390-light.png) · [Dark](shots/screenshots/answer-escalation-390-dark.png) | [Light](shots/screenshots/answer-escalation-1024-light.png) · [Dark](shots/screenshots/answer-escalation-1024-dark.png) | [Light](shots/screenshots/answer-escalation-1440-light.png) · [Dark](shots/screenshots/answer-escalation-1440-dark.png) |
| Own task answer draft | [Light](shots/screenshots/answer-yours-390-light.png) · [Dark](shots/screenshots/answer-yours-390-dark.png) | [Light](shots/screenshots/answer-yours-1024-light.png) · [Dark](shots/screenshots/answer-yours-1024-dark.png) | [Light](shots/screenshots/answer-yours-1440-light.png) · [Dark](shots/screenshots/answer-yours-1440-dark.png) |
| Squad board with question | [Light](shots/screenshots/squad-board-390-light.png) · [Dark](shots/screenshots/squad-board-390-dark.png) | [Light](shots/screenshots/squad-board-1024-light.png) · [Dark](shots/screenshots/squad-board-1024-dark.png) | [Light](shots/screenshots/squad-board-1440-light.png) · [Dark](shots/screenshots/squad-board-1440-dark.png) |
| Squads overview | [Light](shots/screenshots/squads-390-light.png) · [Dark](shots/screenshots/squads-390-dark.png) | [Light](shots/screenshots/squads-1024-light.png) · [Dark](shots/screenshots/squads-1024-dark.png) | [Light](shots/screenshots/squads-1440-light.png) · [Dark](shots/screenshots/squads-1440-dark.png) |

| State | Capture |
| --- | --- |
| Task answer draft | [task pasted](shots/screenshots/task-pasted.png), [task dropped](shots/screenshots/task-dropped.png), [task uploading](shots/screenshots/task-uploading.png), [task ready](shots/screenshots/task-ready.png) |
| Focus and draft restoration | [task sent focus](shots/screenshots/task-sent-focus.png), [task undo focus](shots/screenshots/task-undo-focus.png), [task undone](shots/screenshots/task-undone.png) |
| Squad and request answer drafts | [squad answer 390 dark](shots/screenshots/squad-answer-390-dark.png), [request answer 390 dark](shots/screenshots/request-answer-390-dark.png) |
| Read-only setup | [setup 390 light](shots/screenshots/setup-390-light.png) |
| Phone form near the bottom edge | [phone controls light](shots/screenshots/phone-controls-light.png), [phone controls dark](shots/screenshots/phone-controls-dark.png) |
| Mixed batch and the next refusal | [limit mixed batch](shots/screenshots/limit-mixed-batch.png), [keep it light](shots/screenshots/keep-it-light.png), [keep it dark](shots/screenshots/keep-it-dark.png) |

## Not run, and why

The suite selection in the brief returned zero matching suites.

| Registered suite | Why |
| --- | --- |
| `board-core` | Its Covers cell is empty. |
| `board-kb-s16` | No sprint path matches its Covers cell. |
| `board-pages` | Its Covers cell is empty. |
| `board-pages-s10` | Its Covers cell is empty. |
| `board-pages-s11` | Its Covers cell is empty. |
| `board-pages-s12` | Its Covers cell is empty. |
| `board-s10` | Its Covers cell is empty. |
| `board-s11` | Its Covers cell is empty. |
| `board-s12` | Its Covers cell is empty. |
| `board-s13` | Its Covers cell is empty. |
| `board-s14` | Its Covers cell is empty. |
| `board-s18` | Its Covers cell is empty. |
| `board-scroll-bottom` | Its Covers cell is empty. |
| `board-themes-s15` | No sprint path matches its Covers cell. |
| `cli-s15` | Its Covers cell is empty. |
| `cli-sprint10` | Its Covers cell is empty. |
| `cli-sprint11` | Its Covers cell is empty. |
| `cli-sprint12` | Its Covers cell is empty. |
| `cli-sprint13` | Its Covers cell is empty. |
| `cli-sprint14` | Its Covers cell is empty. |
| `cli-sprint9` | Its Covers cell is empty. |
| `guard-server-s18` | Its Covers cell is empty. |
| `hosts-s14` | No sprint path matches its Covers cell. |
| `kb-s16` | No sprint path matches its Covers cell. |
| `nudges-s18` | Its Covers cell is empty. |
| `roadmap-s18` | No sprint path matches its Covers cell. |
| `security-s11` | Its Covers cell is empty. |
| `security-s12` | Its Covers cell is empty. |
| `security-s13` | Its Covers cell is empty. |
| `security-s14` | Its Covers cell is empty. |
| `security-s15` | Its Covers cell is empty. |
| `security-s18` | Its Covers cell is empty. |
| `standalone-s15` | Its Covers cell is empty. |

## Bugs to file

### P1 · Ask the PM covers the setup command on mobile Squads

Related to `phone-fab-covers-needs-form`. This is on the Squads overview,
outside the Needs you form and strip covered by that delivery.

- **Steps.** On the fixture in
  [the QA module](../../tests/qa/test_screenshots.py), run the question
  matrix and open `/squads?project=skillpm` at 390 × 844 CSS pixels with
  touch emulation. Start at the top of the page. The `layout` squad has
  a question and the `research` squad is missing its web grant.
- **Expected.** The missing-grant explanation and the command remain
  legible where they appear in the research squad card.
- **Actual.** At rest the floating Ask the PM button sits over the last
  line of the explanation and the right end of
  `pm squad grant research web`. Both modes reproduce it. Scrolling
  reveals the covered text. The button's avoidance logic starts from
  the board's lane layout and considers siblings before it, leaving the
  Squads overview outside that check. [Button behavior](../../pmtool/static/fab-room.js).
- **Evidence.** [390 px light](shots/screenshots/squads-390-light.png)
  and [390 px dark](shots/screenshots/squads-390-dark.png).
