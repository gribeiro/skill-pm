// Board module of the example plugin `hello` (docs/plugins/authoring.md).
// Served as /x/hello/hello.js because pm-plugin.json lists it in
// provides.static. Adds a "hello" chip to the cards of greeted tasks, a
// "Say hello" entry to the command menu, the keys Y and G then Y, and a
// page, /hello (declared in provides.pages), with a "Hello" link in the
// header where it has room.
// Everything registered on `board` is removed by the board when the plugin
// unloads.
export function mount(board) {
  var greeted = {};  // task id -> {task_id, project, slug, ts}

  function refresh() {
    return board.api("GET", "greeted").then(function (data) {
      greeted = {};
      data.greeted.forEach(function (g) { greeted[g.task_id] = g; });
      return data.greeted.length;
    });
  }

  // Shown from the next board render on.
  board.cardChip(function (task) {
    var g = greeted[task.id];
    return g ? { text: "hello", title: "Greeted by the hello plugin at " + g.ts } : null;
  });

  function sayHello() {
    refresh().then(function (n) {
      window.alert("Hello! The hello plugin has greeted " + n + " task(s).");
    }, function (e) {
      window.alert("hello: " + e.message);
    });
  }

  board.command({ title: "Say hello", keywords: "hello greet example plugin", hint: "Y", run: sayHello });

  // Keys: Y anywhere, and G then Y. Pick keys the board doesn't use itself
  // (board.reservedKeys(); pm plugin doctor reports a clash) and declare
  // them in pm-plugin.json's provides.keys.
  board.shortcut({ key: "y", title: "Say hello", run: sayHello });
  board.goKey({ key: "y", title: "Hello", run: sayHello });

  // A page of its own: /hello, listed in pm-plugin.json's provides.pages
  // (the server serves the board there; a path the board has itself, like
  // /inbox, is refused). render(box) runs each time the page opens, into an
  // emptied box; the board hides its lanes, strip and filter row meanwhile.
  var pageBox = null;
  function drawPage() {
    if (!pageBox) return;
    var rows = Object.keys(greeted).map(function (id) { return greeted[id]; })
      .filter(function (g) { return !board.state.project || board.state.project === g.project; });
    var list = board.el("ul", "hello-list");
    rows.forEach(function (g) { list.append(board.el("li", null, g.slug + " (" + g.project + "), greeted at " + g.ts)); });
    pageBox.replaceChildren(board.el("p", null, rows.length ? rows.length + " task(s) greeted:" : "No task greeted yet. Add one: pm task add try-it \"Try the plugin\"."), list);
  }
  board.page({ path: "/hello", title: "Hello", render: function (box) {
    pageBox = box;
    drawPage();
    refresh().then(drawPage, function () {});
  } });
  // A link to it in the header's views. It shows only where the header row
  // has room for it; the command menu's "Go to Hello" always leads there.
  board.navLink({ title: "Hello", href: "/hello" });

  board.onEvents(function (events) {
    if (events.some(function (e) { return e.kind === "task_add"; })) refresh().then(drawPage, function () {});
  });

  refresh().catch(function () {});
}
