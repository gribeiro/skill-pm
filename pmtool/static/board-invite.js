// PM local board: the empty board's invitation (docs/design/pass-2.md,
// copy sheet). A project with no tasks at all shows, in place of five empty
// lane stubs, "No tasks yet" and the two ways to get some: Ask the PM (the
// Ask the PM box, as C does) and New task (the New task dialog, as N does).
// The sprint strip above still draws the empty band. Only on the board view
// of one project's whole board (not a squad's, not All projects), not in
// Simple view (660-simple-view.css keeps its lanes), and only once the
// project's tasks are in: a project switch empties the list before the
// refetch, so the invitation waits SETTLE_MS for the condition to hold.
// Built once and only shown or hidden, so a poll never touches its buttons.
import { $, ALL, el, feature, state } from "/core.js";
import { openAsk } from "/ask.js";
import { openCreate } from "/create.js";

var SETTLE_MS = 400;
var box = null, timer = null;

function build() {
  box = el("section", "board-invite");
  box.id = "board-invite";
  box.hidden = true;
  box.setAttribute("aria-labelledby", "board-invite-title");
  var h = el("h2", null, "No tasks yet");
  h.id = "board-invite-title";
  var p = el("p", null, "Ask the PM for the first ones, or write one yourself.");
  var ask = el("button", "primary", "Ask the PM");
  ask.type = "button";
  ask.id = "board-invite-ask";
  ask.addEventListener("click", function () { openAsk({ from: ask }); });
  var create = el("button", null, "New task");
  create.type = "button";
  create.id = "board-invite-create";
  create.addEventListener("click", function () { openCreate(create); });
  var actions = el("p", "board-invite-actions");
  actions.append(ask, create);
  box.append(h, p, actions);
  var board = $("board");
  board.parentNode.insertBefore(box, board);
}

// The project's tasks are in and there are none (nor any hidden in closed
// sprints, which #closed-empty speaks for). Leaving a squad's board empties
// the list and refetches in the same project: tasksGen (poll.js) says the
// list is this gen's, or a slow refetch read as "No tasks yet".
function emptyProject() {
  return state.ready && state.view === "board" && state.project !== ALL &&
    state.squad === ALL && !state.squadMissing && state.squadsFor === state.project &&
    state.tasksGen === state.gen &&
    !state.tasks.length && $("closed-empty").hidden && !$("board").hidden;
}

function show(on) {
  if (box.hidden === !on) return;
  box.hidden = !on;
}

function render() {
  if (!box) build();
  if (!emptyProject()) {
    clearTimeout(timer);
    timer = null;
    show(false);
    return;
  }
  if (!box.hidden || timer) return;
  timer = setTimeout(function () {
    timer = null;
    show(emptyProject());
  }, SETTLE_MS);
}

feature({ name: "board-invite", order: 380, render: render });
