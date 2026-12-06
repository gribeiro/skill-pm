"""Run the shipped recipes on the seeded demo with a scripted fake model."""

import json
from pathlib import Path
import shutil
from unittest import mock

from pmtool import db, kb, skill_commands, skill_runtime, skills, sprint_updates
from pmtool import text_mask, triage
from pmtool.plugins import state as plugin_state
from scripts.board_shots import seed
from tests.skill_fakes import SkillRunCase
from tests.test_skill_commands import GateCase

SORT = "builtin-sort-triage"
STATUS = "builtin-sprint-status"
TIDY = "builtin-tidy-knowledge"
STANDUP = "builtin-stand-up"


class ShippedSkillJobsTest(SkillRunCase):
    def job(self, slug):
        return self.pj("skill", "show", slug)["job"]

    def edit(self, slug, **changes):
        return skills.edit(self.conn, "demo", slug, {
            "revision": self.job(slug)["revision"], "changes": changes,
        }, writer=text_mask.USER)["job"]

    def finish(self, run_id):
        run = self.wait_state(run_id, ("succeeded", "failed", "timed_out"))
        self.assertEqual(run["state"], "succeeded", run)
        return run

    def answer(self, run):
        path = Path(self.tmp) / "answer.json"
        path.write_text(json.dumps({"ask_id": run["question"]["ask_id"],
                                    "text": "Continue with the clear cases."}),
                        encoding="utf-8")
        self.pj("skill", "answer", str(run["id"]), "--file", str(path))
        return self.finish(run["id"])

    def command_results(self, *codes):
        outs = self.pm_results()
        self.assertEqual([out["rc"] for out in outs], list(codes), outs)
        return [json.loads(out["out"]) for out in outs]

    def check_links(self, run, expected):
        links = run["links"]
        self.assertCountEqual([(l["kind"], l["ref"], l["action"]) for l in links],
                              expected)
        events = {eid: event for eid, _, event in self.events()}
        for link in links:
            self.assertTrue(link["available"], link)
            self.assertEqual(events[link["event_id"]]["skill_run"], run["id"])

    def test_clean_project_has_the_shipped_recipes(self):
        expected = {
            SORT: ("Sort new triage items",
                   "Turn clear findings into backlog tasks and link clear duplicates.",
                   ["task list", "task show", "triage accept", "triage duplicate",
                    "triage list", "triage show"]),
            STATUS: ("Write the sprint’s status",
                     "Post a short status update on the active sprint.",
                     ["sprint show", "sprint update", "task list", "task show"]),
            TIDY: ("Tidy the knowledge base",
                   "Clarify short summaries and flag entries that may overlap.",
                   ["kb edit", "kb list", "kb show"]),
            STANDUP: ("Read the last stand-up",
                      "Save a short recap and file the agreed next actions in Triage.",
                      ["kb add", "triage add"]),
        }
        jobs = self.pj("skill", "list")["jobs"]
        self.assertEqual([j["slug"] for j in jobs], list(expected))
        for job in jobs:
            slug = job["slug"]
            title, description, commands = expected[slug]
            self.assertEqual((job["title"], job["description"]), (title, description))
            allowed = commands + ["skill done"]
            if slug != STANDUP:
                allowed.append("skill ask")
            self.assertEqual(job["commands"], sorted(allowed))
            self.assertEqual(job["source_ids"], [])
            self.assertEqual(job["builtin"], {
                "key": slug.removeprefix("builtin-"), "version": 1,
                "customized": False, "available_version": 1,
            })
            self.assertEqual((job["revision"], job["max_minutes"]), (0, 10))
            self.assertEqual((job["read_folders"], job["write_folders"]), ([], []))
            for field in ("id", "model", "budget_cents", "created", "updated"):
                self.assertIsNone(job[field])
            reason = "Choose a notes or mail source." if slug == STANDUP else "Choose an available model."
            self.assertEqual(job["run_disabled_reason"], reason)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM skill_jobs").fetchone()[0],
                         0)

    def test_sort_triage_accepts_and_links_duplicates_with_one_cap(self):
        seed(self.conn, n_tasks=8)
        project = "demo"
        known = db.get_task(self.conn, project, "t05-run-history-in-the-task")
        duplicate = triage.add_item(self.conn, project, known["title"], known["detail"])
        clear = [triage.add_item(self.conn, project, f"Fix missing log field {n}",
                                 f"The output omits field {n}.")
                 for n in range(10)]
        unclear = triage.add_item(self.conn, project, "It feels off", "No details.")
        more_unclear = [triage.add_item(self.conn, project, f"Vague finding {n}",
                                        "No details.")
                        for n in range(14)]
        items = [duplicate, *clear, unclear, *more_unclear]
        accepts = [["triage", "accept", str(item["id"])] for item in clear]
        self.edit(SORT, model=self.MODEL)
        self.pm_lines(
            ["triage", "list"], ["triage", "show", str(duplicate["id"])],
            ["task", "list"], ["task", "show", known["slug"]],
            ["triage", "add", "Do not file this", "--detail", "Outside the recipe"],
            ["triage", "duplicate", str(duplicate["id"]), known["slug"]],
            *accepts[:4], ["skill", "ask", "--text", "May I leave the vague item new?"])
        summary = "Examined 25, accepted 9, linked 1 duplicate and left 15 new."
        self.pm_lines(*accepts[4:], ["skill", "done", "--summary", summary,
                                    "--detail", "Fourteen lacked details. One hit the change limit."],
                      segment=2)
        run = self.wait_state(self.start(SORT)["id"], ("waiting", "failed"))
        self.assertEqual(run["state"], "waiting", run)
        run = self.answer(run)
        outs = self.command_results(0, 0, 0, 0, 2, 0, *([0] * 10), 2, 0)
        self.assertEqual([item["id"] for item in outs[0]["items"]],
                         [item["id"] for item in items[:25]])
        self.assertEqual(outs[4], {"error": "This saved job does not allow triage add."})
        self.assertEqual(outs[-2], {"error": skill_commands.LIMIT_CHANGES})
        self.assertEqual(run["result"]["summary"], summary)
        self.assertTrue(all("make at most 10 changes." in r["brief"]
                            for r in self.records()))
        expected = [("triage", duplicate["id"], "duplicate"),
                    ("task", known["slug"], "linked")]
        for out in outs[6:10] + outs[11:16]:
            task = db.get_task(self.conn, project, out["task"])
            self.assertEqual((task["status"], task["sprint"]), ("backlog", None))
            expected.extend([("triage", out["id"], "accepted"),
                             ("task", out["task"], "created")])
        self.check_links(run, expected)
        self.assertCountEqual([item["id"] for item in triage.list_items(
            self.conn, project, "new")],
            [item["id"] for item in [clear[-1], unclear, *more_unclear]])

    def test_sprint_status_reads_its_sprint_and_posts_once(self):
        seed(self.conn, n_tasks=8)
        self.edit(STATUS, model=self.MODEL)
        current = "Board polish"
        known = "t05-run-history-in-the-task"
        foreign = "t01-sprint-picker-on-the-boa"
        old = sprint_updates.add_sprint_update(
            self.conn, "demo", current, "on-track", "Started work on board polish.")
        update = ("Goal: Board polish work. One task each in backlog, review "
                  "and done. The records do not show which work moved "
                  "since the last update. Finish reviewing the pending task.")
        self.pm_lines(
            ["sprint", "show"], ["task", "list"], ["task", "show", known],
            ["task", "list", "Foundations"], ["task", "show", foreign],
            ["triage", "list"],
            ["sprint", "update", "on-track", "--body", update],
            ["sprint", "update", "at-risk", "--body", "Do not post twice."],
            ["skill", "done", "--summary", "Posted an on-track update for Board polish."])
        run = self.finish(self.start(STATUS)["id"])
        outs = self.command_results(0, 0, 0, 2, 2, 2, 0, 2, 0)
        self.assertEqual(outs[0]["sprint"], {"name": current, "goal": "Board polish work"})
        self.assertEqual(outs[0]["counts"], {
            "backlog": 1, "in_progress": 0, "review": 1, "done": 1, "blocked": 0,
        })
        self.assertEqual(outs[0]["updates"][0]["id"], old["id"])
        self.assertEqual({task["sprint"] for task in outs[1]["tasks"]}, {current})
        self.assertEqual(outs[2]["task"]["slug"], known)
        self.assertEqual(outs[3], {"error": "This saved job reads only its own sprint."})
        self.assertEqual(outs[4], {"error": f"No task {foreign} in this run's reach."})
        self.assertEqual(outs[5], {"error": "This saved job does not allow triage list."})
        self.assertEqual(outs[7], {"error": "This saved job run already posted a sprint update."})
        posted = sprint_updates.get_sprint_update(self.conn, "demo", outs[6]["id"])
        self.assertEqual((posted["sprint"], posted["health"], posted["body"]),
                         (current, "on-track", update))
        self.check_links(run, [("sprint_update", posted["id"], "created")])

    def test_tidy_knowledge_changes_only_ten_summaries_across_both_segments(self):
        seed(self.conn, n_tasks=8)
        self.edit(TIDY, model=self.MODEL)
        entries = [kb.add_entry(self.conn, "demo", f"cache-{n:02d}",
                                f"Cache note {n}", kind="page",
                                body=f"Run {n} observed a stale cache after restart.",
                                tags=["cache"], writer=text_mask.USER)
                   for n in range(26)]
        kb.add_attempt(self.conn, "demo", entries[0]["slug"], "Checked the cache",
                       predicted="The cache may be stale after restart.")
        entries[0] = kb.get_entry(self.conn, "demo", entries[0]["slug"])
        edits = [["kb", "edit", entry["slug"], "--summary", entry["body"]]
                 for entry in entries[:11]]
        self.pm_lines(["kb", "list"], ["kb", "show", entries[0]["slug"]],
                      ["kb", "add", "extra", "Extra entry", "--summary", "Forbidden."],
                      *edits[:5], ["skill", "ask", "--text", "Keep the overlap as separate notes?"])
        summary = "Examined 25 entries and clarified 10 summaries."
        self.pm_lines(*edits[5:], ["skill", "done", "--summary", summary,
                                  "--detail", "Cache note 0 and Cache note 1 may overlap."],
                      segment=2)
        run = self.wait_state(self.start(TIDY)["id"], ("waiting", "failed"))
        self.assertEqual(run["state"], "waiting", run)
        run = self.answer(run)
        outs = self.command_results(0, 0, 2, *([0] * 11), 2, 0)
        self.assertEqual([entry["slug"] for entry in outs[0]["entries"]],
                         [entry["slug"] for entry in entries[:25]])
        self.assertEqual(outs[1]["entry"]["body"], entries[0]["body"])
        self.assertEqual(outs[2], {"error": "This saved job does not allow kb add."})
        self.assertEqual(outs[-2], {"error": skill_commands.LIMIT_CHANGES})
        self.assertEqual(run["result"]["summary"], summary)
        self.assertTrue(all("make at most 10 changes." in r["brief"]
                            for r in self.records()))
        self.check_links(run, [("knowledge", e["slug"], "updated") for e in entries[:10]])
        for index, entry in enumerate(entries):
            edited = kb.get_entry(self.conn, "demo", entry["slug"])
            self.assertEqual(edited["summary"], entry["body"] if index < 10 else "")
            for field in ("title", "body", "tags", "attempts", "created_by"):
                self.assertEqual(edited[field], entry[field])

    def test_unavailable_recipes_do_not_launch(self):
        plugin_state.disable(self.conn, "kb", project="demo")
        reasons = {STATUS: ("sprint", "Choose an active sprint."),
                   TIDY: ("kb", "Enable Knowledge for this project to run this job.")}
        for slug in reasons:
            self.edit(slug, model=self.MODEL)
        jobs = {job["slug"]: job for job in self.pj("skill", "list")["jobs"]}
        for slug, (field, reason) in reasons.items():
            self.assertEqual(jobs[slug]["run_disabled_reason"], reason)
            rc, out, err = self.run_pm("--json", *self.P, "skill", "run", slug,
                                       "--revision", str(jobs[slug]["revision"]))
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(json.loads(out), {"error": reason, "field": field})
        self.assertEqual(self.records(), [])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM skill_runs").fetchone()[0],
                         0)

    def test_start_rechecks_the_active_sprint_after_preflight(self):
        seed(self.conn, n_tasks=8)
        job = self.edit(STATUS, model=self.MODEL)

        def close_sprint_during_preflight(*args):
            db.close_sprint(self.conn, "demo", "Board polish")

        with mock.patch.object(skill_runtime, "preflight_runner",
                               side_effect=close_sprint_during_preflight):
            with self.assertRaisesRegex(skills.Invalid, "Choose an active sprint."):
                skill_runtime.start(self.conn, "demo", STATUS, job["revision"], self.repo)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM skill_runs").fetchone()[0],
                         0)

    def test_recipe_upgrade_preserves_model_history_edits_and_deletion(self):
        first = self.edit(SORT, model=self.MODEL)
        self.pm_lines(["triage", "list"], ["skill", "done", "--summary", "No new items."])
        run = self.finish(self.start(SORT)["id"])
        customized = self.edit(STATUS, title="Our sprint report")
        deleted = skills.delete(self.conn, "demo", TIDY, 0)["job"]

        presets = Path(self.tmp) / "presets"
        shutil.copytree(skills.PRESET_DIR, presets)
        for path in presets.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            data.update(version=2, description="Updated packaged description.")
            path.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(skills, "PRESET_DIR", presets):
            preview = self.job(SORT)
            self.assertEqual(preview["revision"], first["revision"] + 1)
            self.assertEqual(preview["description"], "Updated packaged description.")
            upgraded = self.edit(SORT)
            self.assertEqual(upgraded["builtin"]["version"], 2)
            self.assertEqual((upgraded["id"], upgraded["model"]),
                             (first["id"], self.MODEL))
            self.assertEqual(self.job(STATUS), dict(customized, builtin=dict(
                customized["builtin"], available_version=2)))
            self.assertEqual(self.job(TIDY), dict(deleted, builtin=dict(
                deleted["builtin"], available_version=2)))
            self.assertEqual(self.pj("skill", "history", SORT)["runs"][0]["id"], run["id"])
            self.assertEqual(self.result(run["id"]), run)


class ShippedSkillGatePrerequisitesTest(GateCase):
    def test_gate_refuses_if_knowledge_is_turned_off_after_launch(self):
        job = skills.show(self.conn, "demo", TIDY)["job"]
        run_id, env = self.running(commands=job["commands"], builtin_key="tidy-knowledge")
        kb.add_entry(self.conn, "demo", "entry", "An entry", summary="Original")
        plugin_state.disable(self.conn, "kb", project="demo")
        for argv in (("kb", "list"), ("kb", "show", "entry"),
                     ("kb", "edit", "entry", "--summary", "Do not save")):
            self.assertEqual(self.call(env, *argv), ({"error": skill_commands.KB_OFF}, 2))
        self.assertEqual(self.rt(run_id)["mutations"], 0)
        self.assertEqual(kb.get_entry(self.conn, "demo", "entry")["summary"], "Original")

    def test_gate_refuses_to_post_after_the_captured_sprint_closes(self):
        job = skills.show(self.conn, "demo", STATUS)["job"]
        db.add_sprint(self.conn, "demo", "First")
        db.start_sprint(self.conn, "demo", "First")
        _, env = self.running(commands=job["commands"], builtin_key="sprint-status",
                              sprint="First")
        db.close_sprint(self.conn, "demo", "First")
        db.add_sprint(self.conn, "demo", "Second")
        db.start_sprint(self.conn, "demo", "Second")
        self.assertEqual(self.call(env, "sprint", "update", "on-track", "--body", "Good."),
                         ({"error": skill_commands.SPRINT_GONE}, 2))
        self.assertEqual(sprint_updates.list_sprint_updates(self.conn, "demo"), [])
