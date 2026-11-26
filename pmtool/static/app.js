// Placeholder for the local board UI: lists projects from the API.
(function () {
  var list = document.getElementById("projects");
  function show(items) {
    list.textContent = "";
    items.forEach(function (text) {
      var li = document.createElement("li");
      li.textContent = text;
      list.appendChild(li);
    });
  }
  fetch("/api/projects")
    .then(function (r) { return r.json(); })
    .then(function (data) {
      var names = (data.projects || []).map(function (p) {
        return p.name + (p.goal ? " — " + p.goal : "");
      });
      show(names.length ? names : ["(no projects yet)"]);
    })
    .catch(function (err) { show(["Could not load projects: " + err]); });
})();
