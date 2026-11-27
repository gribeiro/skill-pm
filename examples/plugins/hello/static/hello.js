// Board module of the example plugin `hello` (docs/plugins/authoring.md).
// Served as /x/hello/hello.js because pm-plugin.json lists it in
// provides.static. Adds a "hello" chip to the cards of greeted tasks, a
// "Say hello" entry to the command menu and the keys Y and G then Y.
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

  board.onEvents(function (events) {
    if (events.some(function (e) { return e.kind === "task_add"; })) refresh().catch(function () {});
  });

  refresh().catch(function () {});
}
