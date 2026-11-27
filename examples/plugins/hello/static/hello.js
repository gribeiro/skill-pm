// Board module of the example plugin `hello` (docs/plugins/authoring.md).
// Served as /x/hello/hello.js because pm-plugin.json lists it in
// provides.static. Adds a "hello" chip to the cards of greeted tasks and a
// "Say hello" entry to the command menu. Everything registered on `board`
// is removed by the board when the plugin unloads.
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

  board.command({
    title: "Say hello",
    keywords: "hello greet example plugin",
    run: function () {
      refresh().then(function (n) {
        window.alert("Hello! The hello plugin has greeted " + n + " task(s).");
      }, function (e) {
        window.alert("hello: " + e.message);
      });
    }
  });

  board.onEvents(function (events) {
    if (events.some(function (e) { return e.kind === "task_add"; })) refresh().catch(function () {});
  });

  refresh().catch(function () {});
}
