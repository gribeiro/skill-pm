"""Race run starts and worker launches with separate SQLite connections."""

import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from pmtool import cli, launch_claim, squad_runtime
from pmtool.plugins import boot
from tests.test_worker_runtime import WorkerCase


class ModelSlotLaunchRaceTest(WorkerCase):
    def setUp(self):
        super().setUp()
        self.pm("task", "add", "t2", "Task two")
        fake = mock.patch.dict("os.environ", {"FAKE_MODE": "fail"})
        fake.start()
        self.addCleanup(fake.stop)

    def command(self, slug, *, worker):
        command = ("worker", "launch", slug, "--brief", self.brief) if worker \
            else ("run", "start", slug)
        argv = [*self.P, *command, "--model", "local"]
        args = cli.build_parser(argv, plugins=False, lazy=True).parse_args(argv)
        return args

    def start(self, args):
        ctx = cli.Context(args)
        try:
            result, _ = args.func(ctx, args)
        except cli.PMError as exc:
            return args.slug, str(exc)
        finally:
            ctx.close()
        if "pid" in result:
            self.pids.append(result["pid"])
        return args.slug, None

    def race(self, *, worker):
        with ThreadPoolExecutor(max_workers=2) as pool:
            starts = [pool.submit(self.start, self.command(slug, worker=worker))
                      for slug in ("t1", "t2")]
            return [start.result(timeout=30) for start in starts]

    def assert_last_slot(self, results):
        winners = [slug for slug, error in results if error is None]
        losers = [(slug, error) for slug, error in results if error is not None]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(len(losers), 1, results)
        loser, message = losers[0]
        self.assertEqual(message, (
            "pm did not start %s: model local has 1 of 1 worker slots in use "
            "in project demo (running: %s). Wait for one to end, or change "
            "it with `pm project slots local N`." % (loser, winners[0])))
        self.assertEqual(len(self.events("run_start")), 1)
        return winners[0]

    def race_workers(self):
        barrier = threading.Barrier(2, timeout=15)
        held = launch_claim.held

        @contextlib.contextmanager
        def together(*args, **kwargs):
            # Both passed the unlocked check before either can reserve a slot.
            barrier.wait()
            with held(*args, **kwargs) as claim:
                yield claim

        with mock.patch.object(launch_claim, "held", together):
            return self.race(worker=True)

    def test_two_worker_launches_for_one_slot_spawn_once(self):
        self.pm("project", "slots", "local", "1")
        with mock.patch.object(squad_runtime, "_spawn",
                               wraps=squad_runtime._spawn) as spawn:
            self.assert_last_slot(self.race_workers())
        self.assertEqual(spawn.call_count, 1)

    def test_two_run_starts_for_one_slot_record_once(self):
        self.pm("project", "slots", "local", "1")
        barrier = threading.Barrier(2, timeout=15)
        # Both commands have already passed the unlocked pool check.
        with mock.patch.object(boot, "before_run_start",
                               side_effect=lambda *_: barrier.wait()):
            self.assert_last_slot(self.race(worker=False))

    def test_run_start_sees_worker_reservation_before_run_exists(self):
        self.pm("project", "slots", "local", "1")
        reached_spawn = threading.Event()
        resume = threading.Event()
        spawn = squad_runtime._spawn

        def pause_spawn(*args):
            reached_spawn.set()
            if not resume.wait(timeout=15):
                raise AssertionError("worker launch is still blocked")
            return spawn(*args)

        with mock.patch.object(squad_runtime, "_spawn", pause_spawn):
            with ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(self.start, self.command("t1", worker=True))
                try:
                    self.assertTrue(reached_spawn.wait(timeout=15))
                    self.assertEqual(self.events("run_start"), [])
                    manual = self.start(self.command("t2", worker=False))
                finally:
                    resume.set()
                self.assertEqual(self.assert_last_slot(
                    [worker.result(timeout=15), manual]), "t1")

    def test_worker_launches_can_share_a_pool_with_two_free_slots(self):
        self.pm("project", "slots", "local", "2")
        self.assertEqual(self.race_workers(), [("t1", None), ("t2", None)])
        self.assertEqual(len(self.events("run_start")), 2)

    def test_worker_launches_still_succeed_without_model_slots(self):
        self.pm("project", "set", "--max-workers", "1")
        self.assertEqual(self.race_workers(), [("t1", None), ("t2", None)])
        self.assertEqual(len(self.events("run_start")), 2)

    def test_failed_spawn_releases_its_slot(self):
        self.pm("project", "slots", "local", "1")
        with mock.patch.object(squad_runtime, "_spawn",
                               side_effect=OSError("fake spawn failure")):
            with self.assertRaisesRegex(OSError, "fake spawn failure"):
                self.start(self.command("t1", worker=True))
        self.assertEqual(self.events("run_start"), [])
        self.assertEqual(self.start(self.command("t2", worker=False)),
                         ("t2", None))
