## git-review-test-merge-recover-gc.commands

10 | `pm review SLUG [--no-tests] [--test-branch-only] [--against BRANCH]` | commits, files, diff stat, merge check and tests for a task's branch |

20 | `pm test [PATH] [--timeout SECONDS]` | run the project's `test_cmd` in a work tree of its repo; exit 0 on pass, 1 on fail; `--timeout` wins over the project's test time limit for this run |

30 | `pm merge SLUG [--no-tests] [--no-push] [--no-serve] [--no-triage] [--force] [--into squad/NAME] [--wait [SECONDS]]` | merge a reviewed branch into the base (or a squad branch) and mark the task done; `--wait`: wait (default 600 s) for another merge into the same branch instead of failing |

40 | `pm merge SLUG SLUG... \| --ready [--max-test-runs N]` | merge several reviewed branches as one batch, tested once (bisected on failure) |

50 | `pm merge --prepare SLUG... \| --ready [--jobs N]` | merge the base into each task branch and test it, concurrently, before a batch |

60 | `pm recover [--apply] [--squad NAME\|-]` | after a lost session: sort the `in_progress` tasks into review, resume or back to backlog |

70 | `pm gc [--apply] [--squads] [--root DIR]` | remove worker worktrees whose branches are merged or gone; also image files nothing uses and image drafts over 24 hours old (an `images:` line; `--json`: `images`), never an attached image |
