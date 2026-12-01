"""A believable demo project for the README's screenshots and for looking
at the board: one small product team's work, mid-sprint, on every page.

The story: a team builds online booking for a group of four physiotherapy
clinics (project ``bookings``). Patients already book and cancel
online (the closed sprint, with its retro, its QA report and the bugs QA
filed); this sprint sends text reminders and runs a waitlist (cards in
every lane); the next one gives reception a day calendar (planned from a
roadmap goal). Around it: three squads (one archived after the old
calendar was imported) and the QA squad, a Needs you list with two
questions, a request the PM answered, a roadmap mid-dialogue, a squad
thread with a lead's open question, an Insights run (one insight acted
on, one dismissed, one with a follow-up question answered), a knowledge
base with a spike page and outcomes both claimed and observed, triage,
sub-tasks, a duplicate, runs with verdicts, comments and sprint updates.

Everything goes through pm's own store functions (so masking, events and
checks apply); only the clock is simulated: :func:`seed_story` replaces
``pmtool.db.now`` while it runs, so the history spreads over two weeks
that end a few minutes before ``now`` (the current time by default) and
the board never looks stale. The same ``now`` gives the same data.

``scripts/board_shots.py --story`` (and ``--readme``) serve it; the small
:func:`board_shots.seed` stays the tests' default, being several times
faster. Standard library only.
"""

import contextlib
import datetime as _dt
import hashlib
import json

from pmtool import (comments, db, insights_ask, insights_reactions, kb,
                    kb_spike, milestones, qa, relations, requests_store,
                    roadmap as rm, runs, sprint_updates, squad_archive,
                    squad_messages as sm, squads, text_mask, triage)
from pmtool import insights_store as ist

PROJECT = "bookings"
GOAL = ("Patients book, move and cancel physio appointments online at all "
        "four clinics, and reception spends less time on the phone.")
BASE = "main"

S1, S2, S3 = ("Booking basics", "Reminders",
              "Front desk calendar")
SPRINTS = (
    (S1, "A patient can book and cancel a first appointment online"),
    (S2, "Fewer no-shows: text reminders go out and freed slots go to the "
         "waitlist"),
    (S3, "Reception sees and changes the day's bookings in one place"),
)
MILESTONE = "Online booking launch"

USER, AGENT = text_mask.USER, text_mask.AGENT
DAY = 1440


# ---------------------------------------------------------------- clock

class Clock:
    """The simulated time: ``at(day, hour)`` moves it to ``hour`` hours
    into day ``day`` (0 is today, -1 yesterday...). A day starts 9 hours
    before ``now`` minus ``-day`` days, so today's hours 0 to 8.9 are all
    in the past. Each read advances it by a second, so writes made one
    after another keep their order; it never goes back."""

    def __init__(self, now):
        self.end = now.replace(second=0, microsecond=0)
        self.t = None

    def at(self, day, hour=0.0):
        t = self.end + _dt.timedelta(days=day, hours=hour - 9)
        if t >= self.end:
            raise ValueError("day %s hour %s is not in the past" % (day, hour))
        # A busy step reads the clock many times (a second each): the
        # next step starts after it even when scheduled a moment earlier.
        self.t = t if self.t is None else max(t, self.t)

    def read(self):
        self.t += _dt.timedelta(seconds=1)
        return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def simulated(clock):
    real = db.now
    db.now = clock.read
    try:
        yield clock
    finally:
        db.now = real


def sha(slug):
    return hashlib.sha1(("clinic-booking/" + slug).encode()).hexdigest()


# ---------------------------------------------------------------- tasks

# slug: (title, sprint, squad, priority, labels, detail)
TASKS = {
    # Booking basics (closed)
    "slots-by-clinic": (
        "Show open slots for each clinic and therapist", S1, "api", "P0",
        [], "GET /slots?clinic=&therapist=&week= returns the free "
        "45-minute slots, in the clinic's opening hours.\n\nDone when: "
        "the booking page lists a week of slots for each of the four "
        "clinics, and a booked slot is gone from the list."),
    "book-without-account": (
        "Book a first appointment without an account", S1, "web", "P0",
        [], "A new patient picks a slot and gives name, phone and "
        "email. No password.\n\nDone when: a booking made on a phone "
        "shows up in the clinic's calendar within a minute."),
    "confirmation-email": (
        "Confirmation email with a calendar file", S1, "api", "P1",
        ["email"], "Send the booking's time, therapist and clinic "
        "address, with an .ics attachment.\n\nDone when: the file opens "
        "in the three common calendar apps at the right time."),
    "cancel-from-email": (
        "Cancel a booking from the link in the email", S1, "web", "P1",
        [], "One-click link, then a confirm page. The slot goes back "
        "on sale.\n\nDone when: a cancelled slot can be booked again "
        "straight away."),
    "import-old-calendar": (
        "Import upcoming appointments from the old calendar", S1, "import",
        "P1", ["data"], "The spreadsheet calendar has about 2,300 future "
        "appointments across the four clinics.\n\nDone when: every future "
        "appointment is in the new system with its therapist, and the "
        "import report lists what it skipped."),
    "map-therapist-names": (
        "Match therapists in the old calendar to staff accounts", S1,
        "import", "P2", ["data"], "The old calendar uses initials and "
        "nicknames. Build the mapping table with the clinic managers.\n\n"
        "Done when: every name in the old calendar maps to one account."),
    "spike-sms-provider": (
        "Spike: choose an SMS provider for reminders", S1, None, "P1",
        ["spike"], "Compare three providers on price per text, sender "
        "names, delivery reports and a test mode.\n\nDeliverable: "
        "docs/spikes/sms-provider.md\n\nDone when: the doc ends in a "
        "decision the team can act on."),
    "stop-double-bookings": (
        "Stop two patients booking the same slot", S1, "api", "P0",
        ["bug"], "Two clinics saw the same 9:00 slot booked twice "
        "on launch week.\n\nDone when: 50 parallel bookings of one slot "
        "give one booking and 49 'slot just taken' answers, and "
        "rescheduling still works."),
    "reminder-wording": (
        "Agree the reminder wording with the clinic managers", S1, None,
        "P2", ["sms"], "One text, under 160 characters, with the clinic "
        "name, time and how to cancel.\n\nDone when: all four managers "
        "have signed off the wording."),
    # Reminders (active)
    "sms-reminder-24h": (
        "Send a text reminder 24 hours before each appointment", S2, "api",
        "P0", ["sms"], "A job runs every 10 minutes and texts "
        "patients whose appointment starts in 24 hours.\n\nDone when: "
        "each appointment gets exactly one reminder, also across a "
        "restart of the job."),
    "reminder-preferences": (
        "Store each patient's reminder preferences", S2, "api", "P1",
        [], "Text, email or none; default text.\n\nDone when: the "
        "reminder job respects the choice and the booking form sets it."),
    "reply-c-to-cancel": (
        "Let patients reply C to a reminder to cancel", S2, "api", "P1",
        ["sms"], "Inbound texts from the provider's webhook.\n\n"
        "Done when: replying C cancels the next appointment and texts a "
        "confirmation; anything else gets the clinic's phone number."),
    "waitlist-join": (
        "Patients join the waitlist for a fully booked day", S2, "web",
        "P1", ["waitlist"], "A 'Tell me if a slot opens' button on a full day."
        "\n\nDone when: a patient on the waitlist sees their place on the "
        "confirmation page."),
    "clinic-address-map": (
        "Show the clinic's address and a map on the confirmation page", S2,
        "web", "P2", [], "Static map image, address and the nearest "
        "parking.\n\nDone when: each clinic's page shows its own map."),
    "confirmation-map": (
        "Add a map to the booking confirmation", S2, "web", "P2", [],
        "Patients keep phoning to ask where the Eastgate clinic is."),
    "offer-freed-slot": (
        "Offer a freed slot to the first patient on the waitlist", S2,
        "api", "P1", ["sms", "waitlist"], "When a booking is cancelled, text "
        "the first patient waiting for that day with a link to take it."
        "\n\nDone when: a cancelled slot is offered within a minute and "
        "the next patient gets it if the first doesn't answer."),
    "waitlist-offer-expiry": (
        "Waitlist offers expire after two hours", S2, "api", "P1",
        ["waitlist"],
        "After two hours the offer goes to the next patient.\n\nDone "
        "when: an unanswered offer moves on and the first link says the "
        "slot has gone."),
    "text-slot-opened": (
        "Text the patient when a slot opens", S2, "api", "P2", ["sms"],
        "Wording agreed with the clinic managers.\n\nDone when: the text "
        "names the clinic, day and time and links to the offer."),
    "screen-reader-booking": (
        "Booking form works with a screen reader", S2, "web", "P1",
        ["a11y"], "Labels, error messages read out, the slot grid "
        "as a list of buttons.\n\nDone when: a booking can be made with "
        "VoiceOver and with NVDA from start to end."),
    "clinic-sender-name": (
        "Send texts from each clinic's own sender name", S2, "api", "P2",
        ["sms"], "Patients ignore texts from a number they don't know.\n\n"
        "Done when: each clinic's texts arrive from its own name."),
    "reminder-settings-page": (
        "Reminder settings page for each clinic", S2, "web", "P2", [],
        "Managers choose how far ahead reminders go out.\n\nDone when: a "
        "manager changes the time and the next reminders follow it."),
    "no-show-report": (
        "Weekly no-show count for each clinic", S2, None, "P2",
        ["reporting"], "To see whether reminders help.\n\nDone when: "
        "managers get a Monday email with last week's count per "
        "therapist."),
    # Front desk calendar (planned)
    "day-view": (
        "Day view of every therapist's bookings", S3, "web", "P0",
        ["front-desk"],
        "One column per therapist, 7:00 to 20:00.\n\nDone when: reception "
        "sees the whole day on one screen at each clinic."),
    "drag-reschedule": (
        "Move a booking by dragging it to another slot", S3, "web", "P1",
        ["front-desk"], "The patient gets a text about the new time.\n\nDone when:"
        " a dragged booking keeps its patient and notes."),
    "mark-arrived": (
        "Mark a patient as arrived", S3, "web", "P1", ["front-desk"],
        "One tap at the desk; the therapist sees it.\n\nDone when: an "
        "arrival shows on the therapist's list within a few seconds."),
    "print-day-list": (
        "Print the day's list for reception", S3, "web", "P2",
        ["front-desk"],
        "Some clinics still want paper by the phone.\n\nDone when: the "
        "printout fits one page for a normal day."),
    # Not in a sprint yet
    "referral-upload": (
        "Patients attach a referral letter when booking", None, "web", "P2",
        [], "PDF or photo, up to 10 MB."),
    "accounting-export": (
        "Export the day's bookings for the accounting system", None, None,
        "P2", ["reporting"], "A CSV the bookkeeper imports each evening."),
}

QA_BUGS = {
    "bug-email-times-utc": (
        "Confirmation email shows times in UTC, not the clinic's time", "P0",
        "Steps: book 10:00 at the Eastgate clinic. Expected: the email "
        "says 10:00. Actual: it says 09:00 (UTC). Screenshot: "
        "docs/qa/booking-basics/email-time.png. Breaks the done "
        "definition of confirmation-email."),
    "bug-cancel-link-past": (
        "Cancel link shows an error page after the appointment has passed",
        "P1", "Steps: open the cancel link of yesterday's booking. "
        "Expected: 'This appointment has already taken place'. Actual: a "
        "500 error page. Log: docs/qa/booking-basics/cancel-past.log."),
}


def _add(conn, slug, owner="pm", parent=None, deps=(), source=None):
    title, sprint, squad, prio, labels, detail = TASKS[slug]
    db.add_task(conn, PROJECT, slug, title, detail=detail, priority=prio,
                owner=owner, sprint=sprint, squad=squad, labels=labels,
                depends_on=list(deps), source=source, writer=AGENT)
    if parent:
        relations.set_parent(conn, PROJECT, slug, parent)


class Story:
    """The story as a timetable: each step is scheduled at a day and hour
    (``do``), then :meth:`play` runs them in time order with the clock set
    to each one's time, so steps of overlapping work interleave the way
    they would have happened."""

    def __init__(self, conn, clock):
        self.conn, self.c = conn, clock
        self.steps = []

    def do(self, day, hour, fn, *args, **kw):
        self.steps.append((day * 24 + hour, len(self.steps), day, hour, fn,
                           args, kw))

    def play(self):
        for _, _, day, hour, fn, args, kw in sorted(self.steps,
                                                    key=lambda x: x[:2]):
            self.c.at(day, hour)
            fn(*args, **kw)

    # -- task steps, each scheduled
    def move(self, day, hour, slug, status, **fields):
        self.do(day, hour, db.update_task, self.conn, PROJECT, slug,
                status=status, **fields)

    def _start(self, slug, model, note):
        t = db.get_task(self.conn, PROJECT, slug)
        if t["status"] != "in_progress":
            db.update_task(self.conn, PROJECT, slug, status="in_progress",
                           owner="worker", branch="pm/" + slug)
        runs.start_run(self.conn, PROJECT, slug, model=model, note=note)

    def start(self, slug, day, hour, model="opus", note=None):
        self.do(day, hour, self._start, slug, model, note)

    def _finish(self, slug, verdict, outcome, notes):
        runs.finish_run(self.conn, PROJECT, slug, outcome, verdict=verdict)
        if outcome == "ok":
            db.update_task(self.conn, PROJECT, slug, status="review",
                           owner="pm")
        else:
            db.update_task(self.conn, PROJECT, slug, notes=notes)

    def finish(self, slug, day, hour, verdict, outcome="ok", notes=None):
        self.do(day, hour, self._finish, slug, verdict, outcome, notes)

    def _merge(self, slug):
        t = db.get_task(self.conn, PROJECT, slug)
        h = sha(slug)
        db.update_task(self.conn, PROJECT, slug, status="done",
                       notes="Merged into %s (%s)" % (BASE, h[:7]))
        db.log_event(self.conn, PROJECT, "merge", t["id"], {
            "branch": "pm/" + slug, "base": BASE, "merge_sha": h,
            "head_before": sha("before-" + slug), "tests": {
                "returncode": 0, "seconds": 41}, "repo": None,
            "worktree": None, "worktree_removed": True,
            "branch_deleted": True, "warnings": []})

    def merge(self, slug, day, hour):
        self.do(day, hour, self._merge, slug)

    def deliver(self, slug, day, hour, hours, verdict, review_hours=3,
                model="opus"):
        """A run that works, a review and a merge."""
        self.start(slug, day, hour, model=model)
        self.finish(slug, day, hour + hours, verdict)
        self.merge(slug, day, hour + hours + review_hours)

    def comment(self, day, hour, slug, body, author="pm"):
        self.do(day, hour, comments.add_comment, self.conn, PROJECT, slug,
                body, author=author, writer=USER if author == "you"
                else AGENT)


def _prov(conn, author, task=None, model="opus", writer=AGENT):
    return kb.clean_provenance(conn, PROJECT, {
        "writer": writer, "author": author,
        "host": "terminal" if writer == USER else "claude-code",
        "task": task, "model": None if writer == USER else model})


# ---------------------------------------------------------------- story

def seed_story(conn, now=None, project=PROJECT):
    """Seed the clinic booking project into ``conn``; returns its name.
    ``now`` (a UTC datetime; default: the current time) is where the
    story's history ends: its last step is a few minutes before it."""
    if project != PROJECT:
        raise ValueError("the demo story is project %r" % PROJECT)
    now = now or _dt.datetime.now(_dt.timezone.utc)
    clock = Clock(now)
    s = Story(conn, clock)
    _plan(conn, s)
    with simulated(clock):
        s.play()
    return PROJECT


def _setup(conn, s):
    P = PROJECT
    db.upsert_project(conn, P, goal=GOAL, base=BASE, max_workers=3)
    squads.add_squad(conn, P, "web", goal="The patient booking site and the "
                     "front desk pages", scope=["web/**"], writer=AGENT)
    squads.add_squad(conn, P, "api", goal="Scheduling API, reminder jobs and "
                     "the waitlist", scope=["api/**", "jobs/**"],
                     max_workers=2, writer=AGENT)
    squads.add_squad(conn, P, "import", goal="Move future appointments from "
                     "the old spreadsheet calendar", scope=["import/**"],
                     max_workers=1, writer=AGENT)
    qa.configure(conn, P, enabled=True)
    for name, goal in SPRINTS:
        db.add_sprint(conn, P, name, goal=goal, writer=AGENT)
    milestones.add_milestone(
        conn, P, MILESTONE, goal="All four clinics take bookings online; the "
        "phone line is for questions only.",
        target=(s.c.end + _dt.timedelta(days=19)).strftime("%Y-%m-%d"),
        writer=AGENT)
    for name, _ in SPRINTS:
        milestones.set_sprint_milestone(conn, P, name, MILESTONE)


def _plan_sprint_1(conn):
    for slug in ("slots-by-clinic", "book-without-account",
                 "confirmation-email", "import-old-calendar",
                 "spike-sms-provider", "stop-double-bookings"):
        _add(conn, slug)
    _add(conn, "cancel-from-email", deps=["book-without-account"])
    _add(conn, "map-therapist-names", parent="import-old-calendar")
    _add(conn, "reminder-wording", owner="you")


def _plan_sprint_2(conn):
    for slug in ("sms-reminder-24h", "reminder-preferences",
                 "waitlist-join", "clinic-address-map",
                 "offer-freed-slot", "screen-reader-booking",
                 "clinic-sender-name", "reminder-settings-page",
                 "no-show-report"):
        _add(conn, slug)
    _add(conn, "reply-c-to-cancel", deps=["sms-reminder-24h"])
    for slug in ("waitlist-offer-expiry", "text-slot-opened"):
        _add(conn, slug, parent="offer-freed-slot")
    # The PM plans the roadmap goal the user approved as the third sprint.
    desk = next(i for i in rm.list_items(conn, PROJECT)
                if i["title"] == "Front desk calendar")
    for slug in ("day-view", "drag-reschedule", "mark-arrived",
                 "print-day-list"):
        _add(conn, slug, deps=["day-view"] if slug == "drag-reschedule"
             else (), source=rm.SOURCE + str(desk["id"]))
    rm.mark_planned(conn, PROJECT, desk["id"], S3, by=rm.PM)
    for slug in ("referral-upload", "accounting-export"):
        _add(conn, slug)


def _close_sprint_1(conn):
    from pmtool import sprint_update_cli
    retro = db.close_sprint(conn, PROJECT, S1)
    sprint_update_cli.post_close_update(conn, PROJECT, retro)
    qa.plan_after_close(conn, PROJECT, S1, base=BASE)


def _qa_bugs(conn):
    for slug, (title, prio, detail) in QA_BUGS.items():
        db.add_task(conn, PROJECT, slug, title, detail=detail, priority=prio,
                    sprint=S2, labels=["qa", "bug"], writer=AGENT)


def _duplicate(conn):
    title, sprint, squad, prio, labels, detail = TASKS["confirmation-map"]
    db.add_task(conn, PROJECT, "confirmation-map", title, detail=detail,
                priority=prio, owner="worker", sprint=sprint, squad=squad,
                labels=labels, writer=AGENT)
    relations.relate(conn, PROJECT, "confirmation-map", "duplicate",
                     "clinic-address-map")


def _plan(conn, s):
    """The whole story as a timetable (day 0 is today; hours from 9 hours
    before now)."""
    P = PROJECT
    do = s.do
    # Two weeks ago: the project, the vision, the first sprint.
    do(-15, 0.5, _setup, conn, s)
    do(-15, 2, _vision, conn)
    do(-14, 1, _plan_sprint_1, conn)
    do(-14, 1.5, db.start_sprint, conn, P, S1)

    # Booking basics.
    s.deliver("slots-by-clinic", -14, 2, 5, "Slots come from opening hours "
              "minus bookings; 4 clinics x 12 therapists in 80 ms.")
    s.deliver("map-therapist-names", -13, 1, 3, "Mapping table of 48 names "
              "to 41 accounts; 7 nicknames confirmed by the managers.",
              model="sonnet")
    s.start("book-without-account", -13, 2)
    s.finish("book-without-account", -13, 6, "The form lost the chosen slot "
             "after a validation error; sent back.", outcome="failed",
             notes="Run 1 failed: the chosen slot is lost after a validation "
             "error.")
    s.start("book-without-account", -12, 1)
    s.finish("book-without-account", -12, 4, "Slot kept in the form state; "
             "tested on a phone and a laptop.")
    s.merge("book-without-account", -12, 6)
    s.deliver("import-old-calendar", -12, 6.5, 6, "2,281 appointments "
              "imported, 3 skipped (no therapist), listed in the report.")
    s.deliver("confirmation-email", -11, 1, 4, "Email with .ics; times "
              "formatted with the server's locale.", review_hours=5)
    do(-11, 5.5, _kb_email_claim, conn)
    s.start("spike-sms-provider", -11, 2, model="sonnet")
    s.finish("spike-sms-provider", -11, 5, "Write-up compares three "
             "providers; decision: provider B.")
    s.merge("spike-sms-provider", -10, 1)
    do(-10, 1.2, _kb_spike, conn)
    do(-10, 1.5, _kb_sms_numbers, conn)
    s.deliver("cancel-from-email", -10, 2, 4, "Cancel link with a confirm "
              "page; the slot is bookable again at once.", review_hours=20)
    s.start("stop-double-bookings", -9, 1)
    s.finish("stop-double-bookings", -9, 5, "Checks the slot before saving; "
             "the race test still books it twice in 3 of 50 runs.",
             outcome="failed", notes="Run 1 failed: check-then-insert "
             "still races.")
    do(-9, 5.5, _kb_race_1, conn)
    s.move(-8, 3, "reminder-wording", "done", notes="Signed off by all four "
           "clinic managers.")

    # Day -8: sprint 2 planned, sprint 1 closed (QA task), the import
    # squad archived, sprint 2 started.
    do(-8, 4, _plan_sprint_2, conn)
    do(-8, 6, _close_sprint_1, conn)
    do(-8, 6.5, db.start_sprint, conn, P, S2)
    do(-8, 7, squad_archive.archive, conn, P, "import", yes=True,
       caller=sm.board_caller())

    # Reminders.
    s.deliver("reminder-preferences", -7, 1, 3, "Text, email or none per "
              "patient; the booking form asks once.", review_hours=4)
    s.start("qa-booking-basics", -7, 2, model="sonnet")
    s.finish("qa-booking-basics", -6, 3, "6 of 8 done definitions pass; 2 "
             "bugs filed (qa + bug).")
    do(-6, 3.5, _qa_bugs, conn)
    do(-6, 3.7, _kb_email_observed, conn)
    s.merge("qa-booking-basics", -6, 4)
    do(-6, 4.2, _kb_time_zone, conn)
    s.deliver("sms-reminder-24h", -6, 4.5, 6, "Reminder job with a sent "
              "marker per appointment; a restart sends nothing twice.",
              review_hours=20)
    s.deliver("clinic-address-map", -5, 1, 2, "Static map, address and "
              "parking per clinic.", model="sonnet", review_hours=5)
    s.comment(-5, 2, "stop-double-bookings", "This is the one the clinics "
              "keep phoning about. Please keep it first.", author="you")
    s.start("stop-double-bookings", -5, 2.5)
    s.finish("stop-double-bookings", -5, 7, "Unique index on therapist and "
             "start time: 50 of 50 race runs pass, but moving a booking "
             "into its own slot now fails.", outcome="failed",
             notes="Run 2: the race is fixed; rescheduling into the same "
             "slot fails on the index.")
    do(-5, 7.2, _kb_race_2, conn)
    do(-5, 8, _kb_race_2_observed, conn)
    s.comment(-5, 8.2, "stop-double-bookings", "Run 3 keeps the unique "
              "index and lets a booking move within its own slot. QA's race "
              "script stays as the test.")
    do(-4, 1, _duplicate, conn)
    s.deliver("waitlist-join", -4, 2, 5, "Waitlist button on full days; the "
              "patient sees their place.", review_hours=26)
    s.start("screen-reader-booking", -3, 1)
    s.deliver("reply-c-to-cancel", -3, 2, 5, "Inbound webhook; C cancels the "
              "next appointment, anything else gets the clinic's number.",
              review_hours=20)
    s.move(-2, 3.5, "clinic-sender-name", "blocked", owner="pm",
           notes="Waiting on the SMS provider to approve the four clinic "
           "sender names.")
    s.comment(-2, 3.6, "clinic-sender-name", "The provider says approval "
              "takes three to five working days. Nothing to do until then.")
    do(-2, 4, _request, conn, s)
    do(-2, 4.6, _request_reply, conn)
    s.finish("screen-reader-booking", -2, 6, "Labels, live error messages "
             "and the slot grid as buttons; tried with VoiceOver and NVDA.")
    s.comment(-2, 6.5, "screen-reader-booking", "Tested with VoiceOver on "
              "Safari and NVDA on Firefox: every field is read with its "
              "label, and errors are read out when they appear.",
              author="worker")
    # Reviewed; auto_merge is off, so it waits on you: "Merge this?".
    do(-2, 7, db.update_task, conn, P, "screen-reader-booking", owner="you")
    _insights(conn, s)
    _triage(conn, s)
    do(-1, 7, sprint_updates.add_sprint_update, conn, P, S2, "at-risk",
       "Reminders are live at all four clinics and the waitlist takes "
       "sign-ups. Double bookings need a third try (rescheduling broke), "
       "and the clinic sender names wait on the SMS provider. Offering "
       "freed slots starts tomorrow; expiry may slip to next sprint.",
       author="pm", writer=AGENT)
    _roadmap(conn, s)
    _today(conn, s)


# ---------------------------------------------------------------- knowledge

def _kb_spike(conn):
    slug = "spike-sms-provider"
    text = (
        "# Spike: an SMS provider for reminders\n\n"
        "Decision: use provider B. It is the only one with a sender name "
        "per clinic, delivery reports by webhook and a test mode with "
        "fixed numbers, at 4.1p a text.\n\n"
        "| | A | B | C |\n|---|---|---|---|\n"
        "| Price per text | 3.6p | 4.1p | 5.0p |\n"
        "| Sender name per clinic | no | yes | yes |\n"
        "| Delivery reports | polling | webhook | webhook |\n"
        "| Test mode | no | yes | sandbox account |\n"
        "| Inbound replies | extra fee | included | included |\n\n"
        "## Risks\n\nSender names need the provider's approval, which "
        "takes three to five working days per name. Ask for all four at "
        "once, before the reminder sprint starts.\n\n"
        "## Cost\n\nAbout 2,000 appointments a month across the clinics: "
        "about 82 a month for reminders, before replies.")
    path = "docs/spikes/sms-provider.md"
    body = kb_spike.page_body(text, path, sha(slug), slug)
    kb.add_entry(conn, PROJECT, slug, TASKS[slug][0], kind="page",
                 summary=kb_spike.decision(text), body=body,
                 tags=[kb_spike.TAG], tasks=[slug], writer=AGENT,
                 prov=_prov(conn, "worker", task=slug, model="sonnet"))


def _kb_sms_numbers(conn):
    kb.add_entry(conn, PROJECT, "conv-sms-test-numbers", "Tests text the "
                 "provider's test numbers, never a real phone", kind="page",
                 summary="SMS tests run in the provider's test mode with its "
                 "fixed numbers.", body="Use provider B's test mode and its "
                 "fixed test numbers in every test and demo. A real phone "
                 "number in a fixture is a bug.",
                 tags=["convention", "sms", "test"], writer=AGENT,
                 prov=_prov(conn, "pm"))


def _kb_time_zone(conn):
    kb.add_entry(conn, PROJECT, "conv-clinic-time-zone", "Times: store UTC, "
                 "show the clinic's time zone", kind="page",
                 summary="Every time is stored in UTC and shown in the "
                 "clinic's zone, in pages, emails, texts and .ics files.",
                 body="Store every time in UTC. Show it in the clinic's "
                 "time zone (clinics.tz), never the server's or the "
                 "browser's: pages, emails, texts and calendar files.\n\n"
                 "Tests book at 10:00 in a clinic whose zone is not UTC "
                 "and check the shown time.",
                 tags=["convention", "time"], tasks=["bug-email-times-utc"],
                 writer=AGENT, prov=_prov(conn, "pm"))


def _kb_email_claim(conn):
    kb.add_entry(conn, PROJECT, "email-times-wrong-zone", "Booking emails "
                 "show the wrong hour", summary="Times are formatted with "
                 "the server's zone (UTC), so emails are an hour off for "
                 "half the year.", tags=["email", "time"],
                 tasks=["confirmation-email"], writer=AGENT,
                 prov=_prov(conn, "pm"))
    kb.add_attempt(conn, PROJECT, "email-times-wrong-zone", "Format times "
                   "with the server's locale settings", rationale="The "
                   "server runs in the clinics' country", predicted="The "
                   "email shows the booked time", files=["api/email.py"],
                   outcome="worked", observed="Email tests pass",
                   writer=AGENT, prov=_prov(conn, "worker",
                                            task="confirmation-email"))


def _kb_email_observed(conn):
    kb.link_task(conn, PROJECT, "email-times-wrong-zone",
                 "bug-email-times-utc", writer=AGENT,
                 prov=_prov(conn, "qa", task="qa-booking-basics",
                            model="sonnet"))
    kb.confirm(conn, PROJECT, "email-times-wrong-zone", 1, "QA booked 10:00 "
               "at Eastgate: the email said 09:00 (bug-email-times-utc)",
               status="failed", writer=AGENT,
               prov=_prov(conn, "qa", task="qa-booking-basics",
                          model="sonnet"))


def _kb_race_1(conn):
    kb.add_entry(conn, PROJECT, "double-booking-race", "Two patients can "
                 "book the same slot", summary="The free-slot check and the "
                 "insert are separate steps, so two bookings a few "
                 "milliseconds apart both see the slot free.",
                 tags=["api", "bug"], tasks=["stop-double-bookings"],
                 writer=AGENT, prov=_prov(conn, "pm"))
    kb.add_attempt(conn, PROJECT, "double-booking-race", "Check the slot is "
                   "still free just before saving the booking",
                   rationale="The first check happens when the page loads, "
                   "minutes earlier", predicted="The 50-request race test "
                   "books the slot once in 50 of 50 runs",
                   files=["api/bookings.py"], outcome="failed",
                   observed="Race test: the slot was booked twice in 3 of "
                   "50 runs", writer=AGENT,
                   prov=_prov(conn, "worker", task="stop-double-bookings"))


def _kb_race_2(conn):
    kb.add_attempt(conn, PROJECT, "double-booking-race", "Unique index on "
                   "(therapist, start); a clash answers 'slot just taken'",
                   rationale="Attempt 1 failed: only the database can "
                   "decide between two writers", predicted="Race test 50 "
                   "of 50; the reschedule tests still pass",
                   files=["api/bookings.py", "api/migrations/0007.sql"],
                   outcome="worked", observed="Race test passes 50 of 50",
                   writer=AGENT,
                   prov=_prov(conn, "worker", task="stop-double-bookings"))


def _kb_race_2_observed(conn):
    kb.confirm(conn, PROJECT, "double-booking-race", 2, "QA's race script "
               "on the branch: 50 of 50 pass; moving a booking to a later "
               "time in its own slot fails with 'slot just taken'",
               status="mixed", writer=AGENT,
               prov=_prov(conn, "qa", task="qa-booking-basics",
                          model="sonnet"))


# ---------------------------------------------------------------- requests

def _request(conn, s):
    requests_store.add_request(
        conn, PROJECT, "Could the waitlist offer a freed slot to whoever has "
        "been waiting longest, rather than whoever joined that day's list "
        "first?", writer=USER)


def _request_reply(conn):
    r = requests_store.list_requests(conn, PROJECT)[0]
    reply = ("Yes. Today a freed slot goes to the first patient on that "
             "day's list. I added 'longest wait first' to "
             "offer-freed-slot, which is next in the api squad's queue; it "
             "ships this sprint.")
    requests_store.add_message(conn, PROJECT, r["id"], reply, author="pm",
                               writer=AGENT)
    requests_store.update_request(conn, PROJECT, r["id"], reply=reply,
                                  status="answered",
                                  task_slugs=["offer-freed-slot"],
                                  cost_usd=0.31, writer=AGENT)


# ---------------------------------------------------------------- insights

INSIGHTS = [
    {"key": "double-booking-fixes-dont-hold", "rank": 1,
     "headline": "Double bookings: two fixes in two sprints, and the bug is "
                 "still open",
     "facts": "The first fix {{failed the race test|k1}}. The second passed "
              "it, but QA's race script then found that {{moving a booking "
              "within its own slot fails|k2}}. The task has had {{2 failed "
              "runs over 2 sprints|t1}}.",
     "why": "Each fix was tested only for the case that broke last time.",
     "change": "Run QA's race script on every change to api/bookings.py, "
               "not only at sprint end.",
     "receipts": [
         {"id": "k1", "type": "kb", "title": "Two patients can book the same "
          "slot, attempt 1", "entry": "double-booking-race", "attempt": 1,
          "quote": "the slot was booked twice in 3 of 50 runs"},
         {"id": "k2", "type": "kb", "title": "Two patients can book the same "
          "slot, attempt 2", "entry": "double-booking-race", "attempt": 2,
          "quote": "moving a booking to a later time in its own slot fails"},
         {"id": "t1", "type": "task", "title": "Stop two patients booking "
          "the same slot", "task": "stop-double-bookings"}],
     "actions": [{"kind": "file_task", "title": "Run the booking race "
                  "script on every change to api/bookings.py",
                  "detail": "Add QA's race script to the merge checks for "
                  "the api squad.", "priority": "P1",
                  "labels": ["test"]}]},
    {"key": "time-zone-bugs", "rank": 2,
     "headline": "Both bugs QA found in Booking basics are about time",
     "facts": "QA filed {{2 bugs|q1}}: {{times in UTC on the email|t2}} "
              "and {{an error after the appointment has passed|t3}}.",
     "why": "Times are formatted in three places with three rules.",
     "change": "One helper formats every time in the clinic's zone.",
     "receipts": [
         {"id": "q1", "type": "qa", "title": "QA report: Booking basics",
          "path": "docs/qa/booking-basics.md", "line": 31,
          "quote": "Bugs filed: 2"},
         {"id": "t2", "type": "task", "title": "Confirmation email shows "
          "times in UTC", "task": "bug-email-times-utc"},
         {"id": "t3", "type": "task", "title": "Cancel link error after the "
          "appointment", "task": "bug-cancel-link-past"}],
     "actions": [{"kind": "convention", "title": "Times: one helper, the "
                  "clinic's zone", "detail": "Format every shown time with "
                  "times.local(clinic, t)."}]},
    {"key": "reviews-wait-on-you", "rank": 3,
     "headline": "Finished work waits most of a day for your review",
     "facts": "This sprint a task waited {{17 hours|s1}} in review on "
              "average, against {{8 hours|s2}} in Booking basics.",
     "why": "Three tasks reached review in the evening and were merged the "
            "next afternoon.",
     "change": "Merge small reviews from your phone, or let the PM merge "
               "tasks whose checks pass.",
     "trend": {"type": "bars", "caption": "Average hours in review",
               "receipt": "s1", "x": ["Booking basics", "Reminders"],
               "values": [8, 17], "unit": "h"},
     "receipts": [
         {"id": "s1", "type": "stat", "title": "Sprint figures: Reminders",
          "sprint": "Reminders",
          "measure": "review wait", "quote": "17 hours on average"},
         {"id": "s2", "type": "stat", "title": "Sprint figures: Booking "
          "basics", "sprint": "Booking basics", "measure": "review wait",
          "quote": "8 hours on average"}],
     "actions": [{"kind": "setting", "title": "Let the PM merge tasks whose "
                  "checks pass", "field": "auto_merge", "value": True}]},
]


class _Run:
    def __init__(self):
        self.id, self.ids, self.q = None, {}, None


def _insights(conn, s):
    P, run = PROJECT, _Run()

    def start():
        run.id = ist.start_run(conn, P, kind="manual", sprint=S2, by=ist.YOU,
                               sources={"sprints": 2, "qa_reports": 1,
                                        "kb_entries": 5, "findings": 3})["id"]

    def add(ins):
        run.ids[ins["key"]] = ist.add_insight(conn, P, run.id, ins)["id"]

    def done():
        ist.update_run(conn, P, run.id, model="opus", cost_usd=1.84,
                       turns=31)
        ist.finish_run(conn, P, run.id)

    def react():
        insights_reactions.act(conn, P, run.ids[INSIGHTS[0]["key"]], 0,
                               by=ist.YOU, writer=USER,
                               slug="race-script-on-merge", sprint=S2)
        insights_reactions.react(conn, P, run.ids["time-zone-bugs"],
                                 "dismissed", "We have this already: "
                                 "conv-clinic-time-zone went in the day QA "
                                 "found these, and both bugs are being "
                                 "fixed to it.", by=ist.YOU, writer=USER)

    def ask():
        ins = ist.get_insight(conn, P, run.ids["reviews-wait-on-you"])
        q = insights_ask.add_question(
            conn, P, ins["id"], "Which tasks waited longest, and was "
            "anything held up behind them?", writer=USER)
        run.q = (q["id"], ins)

    def answer():
        qid, ins = run.q
        insights_ask.store_answer(conn, P, qid, insights_ask.clean_answer({
            "text": "{{waitlist-join|a1}} waited longest, then "
                    "{{sms-reminder-24h|a2}}. One task was held up: "
                    "{{reply-c-to-cancel|a3}} depends on the reminder job "
                    "and could not start until it merged.",
            "receipts": [
                {"id": "a1", "type": "task", "title": "Patients join the "
                 "waitlist for a fully booked day", "task": "waitlist-join"},
                {"id": "a2", "type": "task", "title": "Send a text reminder "
                 "24 hours before each appointment",
                 "task": "sms-reminder-24h"},
                {"id": "a3", "type": "task", "title": "Let patients reply C "
                 "to a reminder to cancel", "task": "reply-c-to-cancel"}]},
            ins))

    s.do(-2, 7, start)
    s.do(-2, 7.1, lambda: ist.set_activity(conn, P, run.id,
                                           "QA reports, 1 of 1"))
    for i, ins in enumerate(INSIGHTS):
        s.do(-2, 7.2 + i * 0.1, add, ins)
    s.do(-2, 7.6, done)
    s.do(-1, 0.5, react)
    s.do(-1, 0.7, ask)
    s.do(-1, 0.8, answer)


# ---------------------------------------------------------------- triage

def _triage(conn, s):
    P = PROJECT
    s.do(-1, 1, triage.add_item, conn, P, "Import left 3 appointments "
         "without a therapist", "All three are at the Riverside clinic on "
         "the same Thursday; the old calendar had 'locum' in the therapist "
         "column.", source="worker", from_task="import-old-calendar",
         writer=AGENT)
    s.do(-1, 3, triage.add_item, conn, P, "Waitlist page has nothing to say "
         "when nobody is waiting", "Found while building waitlist-join: "
         "the list is just empty.", source="worker",
         from_task="waitlist-join", labels=["web"], writer=AGENT)

    def declined():
        t = triage.add_item(conn, P, "Rename the 'Book' button to "
                            "'Reserve'", "A patient said 'Book' sounds "
                            "final.", source="you", writer=USER)
        triage.decline(conn, P, t["id"], "The clinics say 'book' on the "
                       "phone and in every letter; keep the same word.",
                       by="you", writer=USER)
    s.do(-1, 4, declined)


# ---------------------------------------------------------------- roadmap

def _vision(conn):
    """The vision, and the first goal the user approved."""
    P = PROJECT
    rm.set_vision(conn, P, "By spring, every appointment at our four clinics "
                  "can be booked, moved or cancelled online, and reception "
                  "spends its time with patients instead of on the phone.",
                  by=rm.YOU, writer=USER)
    rm.say(conn, P, "Reception is the bottleneck: two of the four clinics "
           "have one person on the desk.", by=rm.YOU, writer=USER)
    desk = rm.add_item(conn, P, "Front desk calendar", goal="Reception sees "
                       "and changes the whole day on one screen.",
                       rationale="From your vision: reception's time goes "
                       "back to patients.", by=rm.OWNER)
    rm.approve(conn, P, [desk["id"]], by=rm.YOU)


def _roadmap(conn, s):
    """Yesterday: a round of questions, three proposed goals and a
    suggestion the user removed, one approved and acknowledged by the
    PM."""
    P = PROJECT
    s.do(-1, 7.5, rm.say, conn, P, "New patients are most of our no-shows. "
         "What can booking do about that?", by=rm.YOU, writer=USER)
    s.do(-1, 7.6, rm.ask, conn, P, {"questions": [{
        "header": "Deposits", "question": "Should first visits take a "
        "deposit when they are booked online?", "options": [
            {"label": "Yes, for first visits",
             "description": "Fewer no-shows from new patients"},
            {"label": "Not yet", "description": "Keep booking free for "
             "now"}]}]}, by=rm.OWNER)
    s.do(-1, 7.8, rm.answer, conn, P, {"answers": [
        {"selected": ["Yes, for first visits"]}]}, by=rm.YOU, writer=USER)
    ids = {}

    def propose():
        ids["dep"] = rm.add_item(
            conn, P, "Deposits for first visits", goal="New patients pay a "
            "deposit when they book online.", rationale="You answered: yes, "
            "for first visits.", by=rm.OWNER)["id"]
        rm.add_item(conn, P, "Book group classes online", goal="Pilates and "
                    "back-care classes are booked like appointments.",
                    rationale="From your vision: every appointment online.",
                    by=rm.OWNER)
        rm.add_item(conn, P, "Booking in more languages", goal="The booking "
                    "pages and texts in the three languages patients ask "
                    "for most.", rationale="Suggestion: one in five calls "
                    "to reception is in another language.", by=rm.OWNER)
        ids["app"] = rm.add_item(conn, P, "A patient app", rationale="Sugges"
                                 "tion: an app store presence.",
                                 by=rm.OWNER)["id"]
        rm.say(conn, P, "I proposed three goals after the front desk "
               "calendar, deposits first, and one suggestion of mine. I "
               "left out payment for every visit: you asked only about "
               "first visits.", by=rm.OWNER)

    def decide():
        rm.remove_item(conn, P, ids["app"], by=rm.YOU)
        rm.approve(conn, P, [ids["dep"]], by=rm.YOU)

    s.do(-1, 7.9, propose)
    s.do(-1, 8.2, decide)
    s.do(-1, 8.5, lambda: rm.ack(conn, P, [ids["dep"]], note="Planning this "
                                 "as the sprint after Front desk calendar.",
                                 by=rm.PM))


# ---------------------------------------------------------------- today

def _today(conn, s):
    """Today: runs start, the squads talk, QA files a finding and the web
    squad's lead asks you a question."""
    P = PROJECT
    s.start("offer-freed-slot", 0, 0.5)
    s.do(0, 1, sm.say, conn, P, "web", "The screen reader work comes first "
         "this week; the reminder settings page can wait.", by=sm.YOU,
         writer=USER)
    s.do(0, 1.3, sm.say, conn, P, "web", "Understood. The screen reader "
         "work is in review now; I'll start the settings page after it "
         "merges.", by=sm.LEAD)
    s.do(0, 2, sm.say, conn, P, "api", "Heads up: the slots response gains "
         "the clinic's time zone today (bug-email-times-utc). The web squad "
         "reads it from tomorrow.", by=sm.PM)
    s.do(0, 2.4, sm.say, conn, P, "api", "Noted. The field is 'tz', an IANA "
         "name; old clients ignore it.", by=sm.LEAD)
    s.do(0, 2.5, sm.mark_read, conn, P, "api", sm.YOU)
    s.start("bug-email-times-utc", 0, 3)
    s.start("stop-double-bookings", 0, 4.5)
    s.do(0, 6, triage.add_item, conn, P, "Booking form loses the phone "
         "number when the slot list refreshes", "Seen at 390 px on a slow "
         "connection: the list refreshes every 30 seconds and the form "
         "resets.", source="qa", priority="P1", labels=["web", "bug"],
         writer=AGENT)
    s.do(0, 7.5, sm.ask, conn, P, "web", {"questions": [{
        "header": "Sign-in", "question": "The waitlist page needs to know "
        "who is asking. Which sign-in should I build?", "options": [
            {"label": "Email link", "description": "A one-time link by "
             "email; no password to remember"},
            {"label": "Phone and code", "description": "A 6-digit code by "
             "text; uses the SMS provider, about 4p a sign-in"}]}]},
        by=sm.LEAD)
    s.do(0, 7.6, sm.mark_read, conn, P, "web", sm.PM)
    s.comment(0, 8.6, "offer-freed-slot", "From request #1: offer the slot "
              "to whoever has waited longest, not whoever joined the day's "
              "list first.")
