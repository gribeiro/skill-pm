// PM local board: Create it's one confirmation, for the Insights page's
// "Suggested plugins" (insights-plugins.js; docs/spikes/
// plugin-suggestions.md, sections 8 and 9). It asks the server what Create
// would make (POST .../answer with dry_run: the task, or for a step the
// convention page) and says it before anything is saved: the task's title
// and slug, where it goes (Backlog, P2, no sprint: the PM plans it), and
// that the plugin arrives disabled and how the user turns it on. A
// convention page shows its text as it will be saved. Cancel, then the
// confirming button last (direction.md, Dialogs). Text from the project
// is set with textContent.
import { el, errorText, feature } from "/core.js";
import { say } from "/undo.js";

var dialog = null, heading = null, body = null, returnTo = null;

function build() {
  dialog = el("dialog", "ins-act-dialog psg-dialog");
  dialog.id = "psg-create";
  dialog.setAttribute("aria-labelledby", "psg-create-h");
  var form = el("form", "sheet");
  form.method = "dialog";
  form.noValidate = true;
  var head = el("div", "sheet-head"), x = el("button", "icon", "×");
  heading = el("h2", null, "");
  heading.id = "psg-create-h";
  x.type = "button";
  x.setAttribute("aria-label", "Close");
  x.addEventListener("click", function () { dialog.close(); });
  head.append(heading, x);
  body = el("div", "psg-dialog-body");
  form.append(head, body);
  dialog.append(form);
  dialog.addEventListener("close", function () {
    var to = returnTo;
    returnTo = null;
    if (to && to.isConnected) to.focus({ preventScroll: true });
  });
  document.body.append(dialog);
}

function fact(dl, term, value, mono) {
  var v = el("dd", mono ? "mono" : null, value);
  dl.append(el("dt", null, term), v);
}

function taskParts(d) {
  var name = d.plugin || "NAME", dl = el("dl", "psg-facts");
  fact(dl, "Task", d.title || "");
  fact(dl, "Slug", d.slug || "", true);
  fact(dl, "Goes to", "Backlog, " + (d.priority || "P2") + ", labels " + (d.labels || []).join(" and ") +
       ", no sprint: the PM plans it");
  var off = el("p", "psg-off");
  off.append(el("strong", null, "The plugin arrives disabled. "),
             "When its branch is merged it sits in ", el("code", null, ".pm/plugins/" + name + "/"),
             " and does nothing until you read it and run ", el("code", null, "pm plugin enable " + name),
             " in a terminal in the repository.");
  return [el("p", null, "This files one task for the PM to build the plugin " + name + ". Nothing is saved until you press File the task."),
          dl, off];
}

function pageParts(d) {
  var dl = el("dl", "psg-facts");
  fact(dl, "Title", d.title || "");
  fact(dl, "Slug", d.slug || "", true);
  fact(dl, "Summary", d.summary || "");
  var text = el("pre", "psg-page", d.body || "");
  text.tabIndex = 0;
  text.setAttribute("aria-label", "The page as it will be saved");
  return [el("p", null, "This adds a convention page to the knowledge base, which every worker's brief includes from now on. " +
             "No task and no plugin. Nothing is saved until you press Add the convention."), dl, text];
}

// `from` gets the focus back on Cancel; `calls` {dryRun, confirm} return
// promises; `done(out)` runs after a confirmed Create.
export function openCreate(s, from, calls, done) {
  if (!dialog) build();
  calls.dryRun().then(function (out) {
    var d = (out && out.draft) || null;
    var page = d ? d.kind === "kb" : s.kind === "page";
    returnTo = from;
    heading.textContent = page ? "Add this step as a convention?" : "File a task to build this plugin?";
    var parts;
    if (!d) {
      // Filed before (then taken back): Create files nothing new.
      var m = (out && out.made) || {};
      parts = [el("p", null, m.slug ? "This was filed before as " + m.slug + ": Create it records your answer again and files nothing new."
                                     : "Create it records your answer.")];
    } else parts = page ? pageParts(d) : taskParts(d);
    var err = el("p", "field-error");
    err.hidden = true;
    err.setAttribute("role", "alert");
    var row = el("div", "row"), cancel = el("button", null, "Cancel");
    var ok = el("button", "primary", page ? "Add the convention" : d ? "File the task" : "Create it");
    cancel.type = "button";
    ok.type = "submit";
    cancel.addEventListener("click", function () { dialog.close(); });
    row.append(cancel, ok);
    body.replaceChildren.apply(body, parts.concat([err, row]));
    var form = dialog.querySelector("form");
    var sending = false;
    form.onsubmit = function (e) {
      e.preventDefault();
      if (sending) return;
      sending = true;
      ok.setAttribute("aria-disabled", "true");
      calls.confirm().then(function (res) {
        dialog.close();
        done(res);
      }, function (e2) {
        sending = false;
        ok.removeAttribute("aria-disabled");
        err.textContent = errorText("Couldn't create it: ", e2);
        err.hidden = false;
        ok.focus();
      });
    };
    if (!dialog.open) dialog.showModal();
    ok.focus();
  }, function (err) {
    say(errorText("Couldn't prepare Create it: ", err));
  });
}

feature({ name: "insights-plugins-create", order: 544 });
