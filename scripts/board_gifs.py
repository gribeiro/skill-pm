#!/usr/bin/env python3
"""Record the README's looping demos with headless Chrome and FFmpeg."""

import argparse
import base64
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import board_shots as shots
from pmtool import db, needs_ask, prefs, requests_store, roadmap, server

OUT = shots.ROOT / "docs/design/shots/readme"
BOARD_PROJECT = "clinic-bookings"
BOARD_SPRINT = "Appointment self-service"
ROADMAP_PROJECT = shots.demo_story().PROJECT
REQUEST = "Let patients cancel from their appointment confirmation email."
TASKS = {
    "email-cancel-link": "Add a cancel link to confirmation emails",
    "email-cancel-tests": "Test expired cancellation links",
}
QUESTION_TASK = "waitlist-expiry"
GOAL = "Deposits for first visits"


class Recording:
    def __init__(self, cdp, directory):
        self.cdp = cdp
        self.directory = directory
        self.frames = []

    def wait(self, expression):
        end = time.monotonic() + 15
        while (left := end - time.monotonic()) > 0:
            if self.cdp.evaluate(expression, reply_within=left):
                return
            time.sleep(0.1)
        raise shots.ShotError("the demo did not reach " + expression)

    @staticmethod
    def visible(selector):
        return ("Boolean(document.querySelector(%s)?.getClientRects().length)"
                % json.dumps(selector))

    def click(self, selector):
        self.wait(self.visible(selector))
        box = self.cdp.evaluate("""
            (() => {
              const el = document.querySelector(%s);
              const box = el.getBoundingClientRect();
              return {x: box.x + box.width / 2, y: box.y + box.height / 2,
                      fits: box.top >= 0 && box.bottom <= innerHeight &&
                            box.left >= 0 && box.right <= innerWidth};
            })()
        """ % json.dumps(selector))
        if not box.pop("fits"):
            raise shots.ShotError("control outside the frame: " + selector)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", **box)
        for kind in ("mousePressed", "mouseReleased"):
            self.cdp.call("Input.dispatchMouseEvent", type=kind,
                          button="left", clickCount=1, **box)

    def key(self, key, code, virtual_key):
        for kind in ("keyDown", "keyUp"):
            self.cdp.call("Input.dispatchKeyEvent", type=kind, key=key,
                          code=code, windowsVirtualKeyCode=virtual_key)

    def frame(self, seconds):
        # Wait for the browser to lay out the preceding input or poll result.
        self.cdp.evaluate(
            "new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(ok)))")
        data = self.cdp.call("Page.captureScreenshot", format="png",
                             fromSurface=True)["data"]
        path = self.directory / ("%03d.png" % len(self.frames))
        path.write_bytes(base64.b64decode(data))
        self.frames.append((path, seconds))

    def open(self, base, path, project, height=None):
        _, width, desktop_height, scale, mobile = shots.VIEWPORTS[0]
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=width,
                      height=height or desktop_height,
                      deviceScaleFactor=scale, mobile=mobile)
        self.cdp.navigate(shots.page_url(base, path, project))
        shots.wait_rendered(self.cdp)
        self.wait('document.querySelector(".brand-name")?.textContent === "SkillPM"')

    def encode(self, ffmpeg, dest):
        manifest = self.directory / "frames.ffconcat"
        manifest.write_text("".join(
            "file %s\nduration %.2f\n" % (path.name, seconds)
            for path, seconds in self.frames), encoding="ascii")
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-filter_complex_threads", "1", "-f", "concat", "-i",
             str(manifest), "-filter_complex",
             "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
             "-fps_mode", "vfr", "-loop", "0", "-final_delay",
             str(round(self.frames[-1][1] * 100)), str(dest)], check=True)


def seed_board(conn):
    """A short sprint with room to see every card in the desktop demos."""
    db.upsert_project(conn, BOARD_PROJECT)
    db.add_sprint(conn, BOARD_PROJECT, BOARD_SPRINT,
                  goal="Let patients manage bookings without calling reception.")
    db.start_sprint(conn, BOARD_PROJECT, BOARD_SPRINT)
    prefs.set_pref(conn, "project", "assistant.enabled", False,
                   project=BOARD_PROJECT)
    for slug, title, status in (
        ("slot-picker", "Show available appointments", "done"),
        ("reschedule-form", "Let patients reschedule online", "review"),
        ("confirm-location", "Add clinic directions to confirmation emails", "in_progress"),
        ("waitlist-notice", "Tell patients when a slot opens", "backlog"),
    ):
        db.add_task(conn, BOARD_PROJECT, slug, title, sprint=BOARD_SPRINT,
                    priority="P2")
        if status != "backlog":
            db.update_task(conn, BOARD_PROJECT, slug, status=status)


def request_to_done(rec, base, conn):
    rec.open(base, "/", BOARD_PROJECT)
    rec.wait(rec.visible('.lane[data-status="backlog"]'))
    rec.frame(0.6)
    rec.key("c", "KeyC", 67)
    rec.wait(rec.visible("#ask-text"))
    rec.frame(0.4)
    words = REQUEST.split()
    for index in range(0, len(words), 2):
        rec.cdp.call("Input.insertText", text=(" " if index else "") +
                     " ".join(words[index:index + 2]))
        rec.frame(0.16 if index + 2 < len(words) else 1.0)
    rec.click("#ask-send")
    rec.wait('document.querySelector("#ask-h")?.textContent.startsWith("Request #")')
    rec.frame(0.8)

    # Replay the PM's answer and task filings through the production stores.
    rid = requests_store.list_requests(conn, BOARD_PROJECT)[0]["id"]
    for slug, title in TASKS.items():
        db.add_task(conn, BOARD_PROJECT, slug, title, sprint=BOARD_SPRINT,
                    priority="P1")
    reply = "I filed two tasks for this sprint: add the link and test expired links."
    requests_store.add_message(conn, BOARD_PROJECT, rid, reply, author="pm")
    requests_store.update_request(conn, BOARD_PROJECT, rid, reply=reply,
                                  status="planned", task_slugs=list(TASKS))
    rec.wait("document.querySelector('#ask').textContent.includes(%s)"
             % json.dumps(reply))
    rec.frame(1.6)
    rec.click("#ask-close")

    for status, seconds in (("backlog", 0.9), ("in_progress", 0.9),
                            ("review", 0.9), ("done", 1.6)):
        for slug in TASKS:
            if status != "backlog":
                db.update_task(conn, BOARD_PROJECT, slug, status=status)
            rec.wait(rec.visible('.lane[data-status="%s"] [data-slug="%s"]'
                                 % (status, slug)))
        rec.frame(seconds)


def answer_question(rec, base, conn):
    db.add_task(conn, BOARD_PROJECT, QUESTION_TASK, "Set the waitlist offer window",
                sprint=BOARD_SPRINT)
    needs_ask.ask(conn, BOARD_PROJECT, QUESTION_TASK, {"questions": [{
        "header": "Offer window",
        "question": "How long should patients have to claim a freed slot?",
        "options": [
            {"label": "30 minutes", "description": "Offer the slot to the next patient sooner"},
            {"label": "2 hours", "description": "Give each patient more time to respond"},
        ],
    }]})
    rec.open(base, "/", BOARD_PROJECT, height=1080)
    row = 'button[data-key="task:%s"]' % QUESTION_TASK
    rec.wait(rec.visible(row))
    rec.frame(1.0)
    rec.click(row)
    panel = "#needs-list .needs-ask:not([hidden])"
    rec.wait(rec.visible(panel + " fieldset"))
    rec.frame(1.7)
    rec.click(panel + " fieldset label:first-of-type")
    rec.frame(1.0)
    rec.click(panel + " .needs-send")
    rec.wait('document.querySelector(".needs-sent")?.textContent'
             '.includes("Sent to the PM: 30 minutes")')
    rec.frame(1.7)


def plan_roadmap(rec, base, conn):
    rec.open(base, "/roadmap", ROADMAP_PROJECT, height=1120)
    approved = '[data-group="approved"]'
    planned = '[data-group="planned"]'
    rec.wait('document.querySelector(%s)?.textContent.includes(%s)'
             % (json.dumps(approved), json.dumps(GOAL)))
    rec.frame(1.7)
    # Replay the PM planning an already approved goal into a real sprint.
    item = next(it for it in roadmap.list_items(conn, ROADMAP_PROJECT)
                if it["title"] == GOAL)
    db.add_sprint(conn, ROADMAP_PROJECT, "First visit deposits", goal=item["goal"])
    db.add_task(conn, ROADMAP_PROJECT, "take-visit-deposit", "Take a deposit on first visits",
                sprint="First visit deposits")
    roadmap.mark_planned(conn, ROADMAP_PROJECT, item["id"], "First visit deposits")
    move = '%s .rm-move[aria-label="Move “%s”"]' % (planned, GOAL)
    rec.wait(rec.visible(move))
    rec.frame(1.5)
    rec.click(move)
    rec.wait(rec.visible('#rm-move-menu [data-act="up"]:not([aria-disabled])'))
    rec.key("ArrowDown", "ArrowDown", 40)
    rec.frame(1.0)
    rec.click('#rm-move-menu [data-act="up"]')
    rec.wait('document.querySelector(%s)?.textContent.includes(%s)'
             % (json.dumps(planned + " .rm-item:has(.rm-move)"),
                json.dumps(GOAL)))
    rec.frame(1.9)


DEMOS = (
    ("request-to-done.gif", request_to_done),
    ("needs-you.gif", answer_question),
    ("roadmap.gif", plan_roadmap),
)


def record(out, chrome_bin, ffmpeg):
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(
            prefix="pm-board-gifs-")))
        # No database argument or fallback to the user's pm configuration.
        os.environ.update(HOME=str(tmp), PM_HOME=str(tmp / "pmhome"),
                          PM_DB=str(tmp / "unused.db"), PM_INSIGHTS_AUTO="0",
                          PM_CLAUDE_BIN="/nonexistent/claude",
                          PM_SECRETS="file", PM_CHROME_ROOT=str(tmp / "chrome"))
        db_file = shots.prepare_db(tmp, story=True)
        conn = stack.enter_context(closing(db.connect(db_file)))
        seed_board(conn)

        srv = server.BoardServer("127.0.0.1", 0, db_path=db_file)
        stack.callback(srv.server_close)
        if srv.server_port == 8765:
            raise shots.ShotError("the demo needs a port other than 8765")
        srv.quiet = True
        srv.repo_hint = str(tmp)
        thread = threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        stack.callback(thread.join, 5)
        stack.callback(srv.shutdown)

        chrome = stack.enter_context(shots.Chrome(chrome_bin))
        chrome.wait_port()
        ws = stack.enter_context(closing(shots.WebSocket(chrome.page_ws_url())))
        cdp = shots.CDP(ws)
        cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": "light"},
            {"name": "prefers-reduced-motion", "value": "reduce"},
        ])
        for filename, scene in DEMOS:
            print("Recording " + filename, flush=True)
            directory = tmp / Path(filename).stem
            directory.mkdir()
            rec = Recording(cdp, directory)
            scene(rec, srv.url, conn)
            rec.encode(ffmpeg, tmp / filename)

        out.mkdir(parents=True, exist_ok=True)
        for filename, _ in DEMOS:
            dest = out / filename
            shutil.copyfile(tmp / filename, dest)
            print("%s (%s bytes)" % (dest, dest.stat().st_size))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT, help="output directory")
    args = parser.parse_args()
    chrome = shots.find_chrome()
    if not chrome:
        parser.exit(2, shots.chrome_missing_message() + "\n")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.exit(2, "board_gifs: FFmpeg is required on PATH to encode GIFs\n")
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, shots._on_sigterm)
    try:
        record(args.out.resolve(), chrome, ffmpeg)
    except (OSError, shots.ShotError, subprocess.CalledProcessError) as e:
        parser.exit(1, "board_gifs: %s\n" % e)
    except KeyboardInterrupt:
        parser.exit(130, "board_gifs: interrupted\n")


if __name__ == "__main__":
    sys.exit(main())
