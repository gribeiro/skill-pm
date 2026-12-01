// PM local board: Settings > Network, whether the board is reachable from
// the local network (`pm serve --lan`, docs/lan.md; GET /api/lan): the
// address, the devices logged in, what plain HTTP means, and the controls
// that close it: Log out this device (a device on the network), Log out
// every device, Stop network access. Opening it is never offered here:
// only the user can, from a terminal on this computer.
import { api, el, errorText, feature } from "/core.js";
import { writeHeaders } from "/api.js";
import { announce } from "/keys.js";
import { settingsSection } from "/settings.js";

var facts = null, notes = null, actions = null, status = null;

function para(cls, parts) {
  var p = el("p", cls);
  parts.forEach(function (x) { p.append(typeof x === "string" ? document.createTextNode(x) : x); });
  return p;
}

function command(text) { return el("code", "mono", text); }

function fact(name, value, mono) {
  facts.append(el("dt", null, name), el("dd", mono ? "mono" : null, value));
}

function button(label, cls, run) {
  var b = el("button", cls || null, label);
  b.type = "button";
  b.addEventListener("click", function () {
    b.disabled = true;
    run().then(function () { b.disabled = false; }, function (err) {
      b.disabled = false;
      say(errorText("Couldn't do that: ", err), true);
    });
  });
  return b;
}

function say(text, error) {
  status.textContent = "";
  status.className = error ? "field-error" : "muted";
  status.textContent = text;
  announce(text);
}

function logoutThisDevice() {
  return fetch("/logout", { method: "POST", headers: writeHeaders({}) }).then(function (r) {
    if (!r.ok) throw new Error("the board answered " + r.status);
    location.assign("/login");
  });
}

function build(b) {
  facts = el("dl", "settings-facts settings-lan-facts");
  notes = el("div", "settings-lan-notes");
  actions = el("div", "settings-lan-actions");
  status = el("p", "muted");
  status.setAttribute("role", "status");
  b.append(para("muted settings-intro", [
    "Whether other devices on your network (a phone, another computer) can open this board. In a terminal, ",
    command("pm lan status"), " shows the same."]), facts, notes, actions, status);
}

function show(s) {
  facts.textContent = "";
  notes.textContent = "";
  actions.textContent = "";
  var lan = s.lan;
  if (!lan) {
    fact("Network", "Not reachable from your network: the board answers only on this computer.");
    fact("Passcode", s.passcode_set ? "Set" : "Not set");
    notes.append(para("settings-help", [
      "To open it to your network, run ", command("pm lan passcode"), " and then ",
      command("pm serve --ensure --lan"), " in a terminal on this computer. Agents can't do it for you."]));
    return;
  }
  fact("Network", "Reachable from your network");
  fact("Address", lan.url, true);
  (lan.names || []).forEach(function (n) { fact("Also as", "http://" + n + ":" + lan.port + "/", true); });
  fact("Devices logged in", String(lan.sessions));
  if (s.this_device && s.this_device.network) fact("This device", "Logged in over the network");
  notes.append(para("settings-help", [
    "It is plain HTTP: anyone on the same network can read the traffic, the passcode at login and the session cookie too. ",
    "Fine on a home network you trust, not on a shared or public one. A device that logs in acts as you: it can start, resume and stop agents, which spend money and run commands on this computer; it can't change model keys, plugins or hosts."]));
  if (s.this_device && s.this_device.network) actions.append(button("Log out this device", null, logoutThisDevice));
  actions.append(button("Log out every device", null, function () {
    return api("POST", "/api/lan/logout-all", {}).then(function (r) {
      say(r.ended === 1 ? "1 device logged out." : r.ended + " devices logged out.");
      if (s.this_device && s.this_device.network) location.assign("/login");
      else open();
    });
  }));
  actions.append(button("Stop network access", "danger", function () {
    return api("POST", "/api/lan/stop", {}).then(function () {
      say("Network access stopped. The board stays on this computer.");
      if (!(s.this_device && s.this_device.network)) setTimeout(open, 600);
    });
  }));
}

function open() {
  facts.textContent = "";
  notes.textContent = "";
  actions.textContent = "";
  facts.append(el("p", "muted", "Loading…"));
  api("GET", "/api/lan").then(show, function (err) {
    facts.textContent = "";
    facts.append(el("p", "field-error", errorText("Couldn't read the network state: ", err)));
  });
}

settingsSection({ id: "network", title: "Network", order: 42,
                  keywords: "network lan phone tablet another device remote wifi passcode login logout reachable",
                  build: build, show: open });

feature({ name: "settings-lan", order: 217 });
