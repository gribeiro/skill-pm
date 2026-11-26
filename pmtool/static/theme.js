// PM local board: the System / Light / Dark theme switch. A classic script
// loaded in <head> before app.css, so the saved choice is on <html> before
// the first paint (no flash of the other theme). data-theme="light"|"dark"
// pins the theme (app.css sets color-scheme from it and every token is a
// light-dark() pair); no attribute means follow the OS. The choice is kept in
// localStorage; when storage is blocked it lasts for this page only.
(function () {
  "use strict";
  var KEY = "pm-theme";
  var CHOICES = ["system", "light", "dark"];
  var root = document.documentElement;
  var memory = "system";   // used when localStorage throws

  function valid(v) { return CHOICES.indexOf(v) >= 0 ? v : "system"; }

  function load() {
    try { return valid(window.localStorage.getItem(KEY)); }
    catch (e) { return memory; }
  }

  function save(v) {
    memory = v;
    try {
      if (v === "system") window.localStorage.removeItem(KEY);
      else window.localStorage.setItem(KEY, v);
    } catch (e) { /* blocked storage: keep it in memory */ }
  }

  function apply(v) {
    if (v === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", v);
    // The UA reads this before app.css applies; keep it in step.
    var meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.setAttribute("content", v === "system" ? "light dark" : v);
    var btns = document.querySelectorAll("[data-theme-choice]");
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute("aria-pressed", btns[i].getAttribute("data-theme-choice") === v ? "true" : "false");
    }
  }

  function choose(v) {
    v = valid(v);
    save(v);
    apply(v);
  }

  function wire() {
    apply(load());
    document.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-theme-choice]") : null;
      if (b) choose(b.getAttribute("data-theme-choice"));
    });
    // Another tab changed the choice.
    window.addEventListener("storage", function (e) {
      if (e.key === KEY || e.key === null) apply(load());
    });
  }

  apply(load());
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
