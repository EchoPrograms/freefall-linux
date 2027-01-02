// The main screen, the menu and dialogs, and which screen is shown (the browser's history holds the stack).

import {session} from "./session.js";
import {$, askCard, composer, drawStage, el, icon, iconButton, marked, name_, set, toast} from "./ui.js";
import {computer} from "./computer.js";
import {notes, pad, tasks, viewer} from "./screens.js";

for (const button of document.querySelectorAll("[data-icon]")) icon(button, button.dataset.icon);

// A page that moved with the web app's port brings its pairing along.
const moved = location.hash.match(/^#token=([^&]+)/);
if (moved) {
  try { session.setToken(decodeURIComponent(moved[1])); } catch { /* not ours */ }
}
history.replaceState({stack: []}, "", location.pathname + location.search);

// --- which screen

let stack = [];
const top = () => stack.at(-1) ?? {s: "main"};
const screens = {tasks: tasks(), notes: notes(), pad: pad(go), viewer: viewer()};
const computing = computer();

export function go(entry) {
  stack = [...stack, entry];
  history.pushState({stack}, "");
  route();
}

const wide = matchMedia("(min-width: 1000px)");
let folded = false;

function route() {
  const now = session.paired ? top() : {s: "main"}, padding = stack.findLast(e => e.s === "companion" || e.s === "independent");
  const name = now.s === "companion" || now.s === "independent" ? "pad" : now.s;
  for (const screen of document.querySelectorAll(".screen"))
    screen.hidden = screen.id !== (session.paired ? name : "setup");
  session.setPad(padding?.s ?? null);
  session.watchTasks(now.s === "tasks", now.task ?? "");
  session.watchNotes(now.s === "notes");
  // The live view of a control pad goes when the pad, or the viewer that it opened, does.
  if (padLive && !(padding && (padding.s === "independent" || now.s === "viewer"))) {
    padLive = false;
    session.setLive(false);
  }
  session.setComputer(now.s === "computer");
  computing.show(now.s === "computer");
  screens.viewer.show(now.s === "viewer" ? now : null);
  place();
  render();
}

let padLive = false;
export function padWatches(on) {
  padLive = on;
  session.setLive(on);
}

/** The conversation is one: on the main screen, or beside computer mode's picture on a wide window. */
function place() {
  const beside = top().s === "computer" && wide.matches;
  const home = beside ? $("#side") : $("#middle");
  if ($("#talk").parentNode !== home) home.append($("#talk"));
  $("#side").hidden = !beside || folded;
  $("#fold").hidden = !wide.matches;
  $("#fold").setAttribute("aria-expanded", !folded);
  name_($("#fold"), folded ? "Show conversation" : "Hide conversation");
  computing.fit();
}
wide.onchange = place;
$("#fold").onclick = () => {
  folded = !folded;
  place();
};

addEventListener("popstate", e => {
  stack = e.state?.stack ?? [];
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  route();
});
for (const button of document.querySelectorAll(".back")) button.onclick = () => history.back();

// --- setup

$("#setup-form").onsubmit = e => {
  e.preventDefault();
  if (!session.pairing) return session.connect();
  const code = $("#code").value.trim();
  if (!/^\d{6}$/.test(code)) {
    toast("Enter the 6-digit code shown on the laptop.");
    return;
  }
  $("#code").value = "";
  session.sendCode(code);
};
$("#again").onclick = () => {
  session.pairing = false;
  session.connect(); // a plain hello: a new code
};
$("#cancel").onclick = () => session.disconnect(false);

function setup() {
  const pairing = session.pairing, connecting = session.connecting;
  $("#code-box").hidden = !pairing;
  set($("#connect"), pairing ? "Pair" : session.denied ? "Try again" : "Connect");
  $("#again").hidden = !(pairing && session.denied);
  $("#connect").disabled = !pairing && connecting;
  $("#cancel").hidden = !(pairing || connecting);
  let message = session.notice;
  if (pairing && !session.denied) message = (message ? message + "\n\n" : "") + "Enter the 6-digit code shown on the laptop.";
  else if (connecting && !message) message = "Connecting…";
  set($("#setup-notice"), message);
  $("#setup-notice").classList.toggle("error", session.denied || !pairing && !connecting);
}

// --- main screen

const mic = iconButton("mic", "Turn microphone on", () => {
  if (session.sound.recording) session.micDown();
  else session.micOn();
});
const message = composer($("#composer"), "Type a request", () => {
  if (session.halts && message.blank()) return session.halt();
  if (session.say(session.draft)) {
    follow = true;
    if (matchMedia("(pointer: coarse)").matches) message.input.blur(); // the answer needs the space
  }
}, [mic]);
const ask = askCard($("#ask-place"));

$("#voice").onclick = () => session.setSound(!session.soundOn);
$("#live").onclick = () => session.setLive(!session.liveOn);
$("#snapshot").onclick = () => session.send({op: "snapshot"});
$("#screen").onclick = () => session.send({op: "screen", on: session.screen === false});
$("#override").onclick = () => session.send({op: "override", on: !session.override});
$("#front").onclick = () => session.send({op: "front"});
$("#stage").onclick = () => go({s: "viewer", stage: true});
$("#ring").onclick = () => pick("Usage", [el("p", {className: "lines", textContent: session.usage})]);
$("#names").onclick = () => modelPicker("guide");

const conversation = $("#conversation"), list = $("#items"), rows = new Map();
let follow = true, height = 0;
conversation.onscroll = () => {
  if (conversation.clientHeight !== height) return; // its size changed, not the user's place
  follow = conversation.scrollTop + conversation.clientHeight >= conversation.scrollHeight - 48;
};
const toEnd = () => {
  height = conversation.clientHeight;
  if (follow) conversation.scrollTop = conversation.scrollHeight;
};
new ResizeObserver(toEnd).observe(conversation);
new ResizeObserver(toEnd).observe(list);

function row(item) {
  if ((item.type === "snapshot" || item.type === "sent") && item.url)
    return el("button", {className: `thumb ${item.type}`, title: item.text, onclick: () => go({s: "viewer", id: item.id})},
      el("img", {src: item.url, alt: item.text}));
  if (item.type === "file") return el("button", {className: "file", textContent: item.text, onclick: () => go({s: "viewer", id: item.id})});
  return el("div", {className: `said ${item.type}`});
}

function talk() {
  for (const [item, r] of rows) {
    if (session.items.includes(item)) continue;
    r.node.remove();
    rows.delete(item);
  }
  for (const item of session.items) {
    let r = rows.get(item);
    if (!r) {
      r = {node: row(item), version: -1};
      rows.set(item, r);
      list.append(r.node);
    }
    if (r.version === item.version) continue;
    r.version = item.version;
    if (!["user", "answer", "error"].includes(item.type)) continue;
    r.node.classList.toggle("open", !item.done);
    // A screen reader reads an answer once, when it is complete, not at every piece of the stream.
    if (item.done && item.type !== "user") r.node.setAttribute("aria-live", "polite");
    if (item.type === "answer") marked(r.node, item.text, {links: item.done});
    else r.node.textContent = item.text;
  }
}

const stage = $("#stage canvas");
session.stageWatchers.add(() => {
  const shown = top().s === "main" && drawStage(stage);
  $("#stage").hidden = !(session.backing || session.ink);
  name_($("#stage"), session.liveOn ? "Live view of the laptop screen" : "Laptop stage");
  return shown;
});

export function chip(button, on, label) {
  set(button, label);
  button.setAttribute("aria-pressed", on);
}

function main() {
  const up = session.connected, ring = $("#ring");
  $("#ring-dot").style.fill = `var(--${up && session.barUp ? "ok" : up || session.connecting && !session.notice ? "secondary" : "error"})`;
  for (const [id, left] of [["#ring-five", session.fiveHour], ["#ring-week", session.week]]) {
    const group = $(id);
    group.style.display = left < 0 ? "none" : "";
    const fill = group.lastElementChild;
    fill.style.strokeDasharray = `${left} 200`;
    fill.style.display = left > 0 ? "" : "none";
    fill.style.stroke = `var(--${left <= 10 ? "error" : left <= 25 ? "warn" : "text"})`;
  }
  ring.disabled = !session.usage;
  ring.setAttribute("aria-label", session.usage || "Usage unknown");
  set($("#title"), session.name || "Freefall");
  const state = !up ? session.connecting && !session.notice ? "Connecting…" : "Not connected"
    : !session.barUp ? "Waiting for the assistant" : [session.status, session.model].filter(Boolean).join(" · ");
  set($("#status"), state);
  $("#names").disabled = !(up && session.barUp && session.guideModels.length);
  $("#glance").hidden = !up;
  const screen = $("#screen");
  screen.hidden = session.screen === null;
  chip(screen, false, session.screen === false ? "Screen off" : "Screen on");
  name_(screen, session.screen === false ? "Screen off, turn on" : "Screen on, turn off");
  chip($("#override"), session.override, session.override ? "Override on" : "Override");
  $("#override").disabled = !(up && session.barUp);
  set($("#notice"), session.notice);
  $("#notice").hidden = up || !session.notice;
  $("#locked").hidden = !(up && session.locked);
  $("#use-here").hidden = !(up && !session.barUp);
  talk();
  set($("#line"), session.line ?? "");
  $("#line").hidden = !session.line || !!session.askId; // the question has it too
  ask();
  const records = session.sound.recording;
  icon(mic, records ? "mic" : "micOff");
  mic.setAttribute("aria-pressed", records && !session.standby);
  name_(mic, !records ? "Turn microphone on" : session.standby ? "Turn microphone off" : "Go on standby");
  icon($("#voice"), session.soundOn ? "sound" : "soundOff");
  name_($("#voice"), session.soundOn ? "Mute voice" : "Unmute voice");
  $("#live").setAttribute("aria-pressed", session.liveOn);
  name_($("#live"), session.liveOn ? "Stop live view" : "Show live view");
  for (const button of [$("#live"), $("#snapshot"), mic]) button.disabled = !up;
  message.bind(session.draft);
  message.update(up, session.halts && message.blank());
}

// --- menu and dialogs

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.addEventListener("click", e => {
    if (e.target.closest(".close") || e.target === dialog && e.offsetX < 0 | e.offsetY < 0 | e.offsetX > dialog.clientWidth | e.offsetY > dialog.clientHeight) dialog.close();
  });
}

function pick(title, body) {
  set($("#pick-title"), title);
  $("#pick-body").replaceChildren(...body);
  $("#pick-dialog").showModal();
}

function modelPicker(scope) {
  const choices = scope === "guide" ? session.guideModels : session.agentModels;
  const selected = scope === "guide" ? session.guideSelected : session.agentSelected;
  if (!session.connected || !session.barUp || !choices.length) return;
  pick(scope === "guide" ? "Model" : "Model for tasks", choices.map(m => {
    const button = el("button", {className: "choice", textContent: m.label, onclick: () => {
      session.selectModel(scope, m.id);
      $("#pick-dialog").close();
    }});
    button.setAttribute("aria-pressed", m.id === selected);
    return button;
  }));
}

function speechSpeed() {
  const value = el("output"), slider = el("input", {type: "range", min: 75, max: 200, step: 5, value: session.speechSpeed});
  slider.setAttribute("aria-label", "Speech speed");
  const show = () => value.textContent = (slider.value / 100).toFixed(2) + "×";
  slider.oninput = () => {
    show();
    session.setSpeechSpeed(Number(slider.value));
  };
  show();
  pick("Speech speed", [slider, value]);
}

const notifications = () => typeof Notification === "undefined" ? "unsupported" : Notification.permission;

session.notify = text => {
  if (notifications() !== "granted") return;
  try {
    new Notification(session.name || "Freefall", {body: text.slice(0, 300), tag: "freefall", icon: "icon.svg"});
  } catch { /* Android's Chrome only lets a service worker show them */ }
};

function menu() {
  const dialog = $("#menu-dialog"), up = session.connected, bar = up && session.barUp;
  const count = session.working > 0 ? `${session.working} working` : session.tasks;
  const entries = [
    ["Computer mode", up, () => go({s: "computer"})],
    ["Companion mode", up, () => go({s: "companion"})],
    ["Independent mode", up, () => go({s: "independent"})],
    ["Notepad", up, () => go({s: "notes"})],
    ["Tasks" + (session.tasks > 0 ? ` (${count})` : ""), up, () => go({s: "tasks", task: ""})],
    ["Model", bar && session.guideModels.length, () => modelPicker("guide")],
    ["Model for tasks", bar && session.agentModels.length, () => modelPicker("agent")],
    ["New conversation", up, () => session.newConversation()],
    ["Speech speed", true, speechSpeed],
    ["Web app", up, webDialog],
    ["Lock laptop", up, () => session.send({op: "lock"})],
    [notifications() === "granted" ? "Notifications are on" : "Notifications", notifications() === "default", () => Notification.requestPermission()],
    ["Forget this laptop", true, () => {
      session.disconnect(true);
      route();
    }],
    ["Disconnect", true, () => {
      session.disconnect(false);
      route();
    }],
  ];
  dialog.replaceChildren(...entries.map(([text, on, run]) => el("button", {className: "choice", textContent: text, disabled: !on, onclick: () => {
    dialog.close();
    run();
  }})));
  dialog.showModal();
}
$("#menu").onclick = menu;

function webDialog() {
  session.send({op: "web"});
  set($("#web-stop"), "Stop web app");
  $("#web-port").value = session.web?.port ?? location.port;
  web();
  $("#web-dialog").showModal();
}

function web() {
  const w = session.web;
  if (!w) return;
  set($("#web-status"), (w.running ? "Running" : w.on ? "On, but not running" : "Stopped") + ` · ${w.browsers} browser${w.browsers === 1 ? "" : "s"} connected`);
  set($("#web-url"), w.url);
  set($("#web-error"), w.error);
}

$("#web-form").onsubmit = e => {
  e.preventDefault();
  session.send({op: "web", port: Number($("#web-port").value)});
};
$("#web-stop").onclick = e => {
  if (e.target.textContent === "Stop web app") return set(e.target, "Press again to stop");
  session.send({op: "web", on: false});
  $("#web-dialog").close();
};

document.addEventListener("click", e => {
  if (!e.target.closest(".unlock")) return;
  $("#password").value = "";
  $("#unlock-dialog").showModal();
  $("#password").focus();
});
// The password is sent and forgotten: never stored, never logged.
$("#unlock-form").onsubmit = () => {
  session.send({op: "password", text: $("#password").value});
  $("#password").value = "";
};
$("#unlock-dialog").addEventListener("close", () => $("#password").value = "");

// --- the whole page

let notesOpened = 0, notesClosed = 0, wakeLock = null, waking = false;

async function awake() {
  const want = session.connected && !document.hidden;
  if (want && !wakeLock && !waking && navigator.wakeLock) {
    waking = true;
    try {
      wakeLock = await navigator.wakeLock.request("screen");
      wakeLock.onrelease = () => wakeLock = null;
    } catch { /* not allowed, for example on low battery */ }
    waking = false;
  } else if (!want && wakeLock) {
    wakeLock.release();
    wakeLock = null;
  }
}

function render() {
  const shown = !$("#setup").hidden;
  if (shown === session.paired) return route(); // paired or forgotten just now
  if (shown) return setup();
  if (session.notesOpened !== notesOpened) {
    notesOpened = session.notesOpened;
    if (top().s !== "notes" && !document.hidden) return go({s: "notes"});
  }
  if (session.notesClosed !== notesClosed) {
    notesClosed = session.notesClosed;
    if (top().s === "notes") return history.back();
  }
  // Files open by themselves.
  if (session.toOpen && top().s === "main" && !document.hidden) {
    const file = session.toOpen;
    session.toOpen = null;
    return go({s: "viewer", id: file.id});
  }
  main(); // also the conversation beside computer mode
  computing.render();
  for (const screen of Object.values(screens)) screen.render(top());
  web();
  awake();
  session.stageChanged();
}

session.watchers.add(render);
session.toast = text => { if (!["main", "computer"].includes(top().s) || $("#talk").offsetParent === null) toast(text); };

// Sound only starts after something the user did.
for (const type of ["pointerdown", "keydown"]) addEventListener(type, () => session.sound.unlock(), {capture: true});

function front() {
  if (document.hidden) return;
  session.link?.wake();
  if (session.connected) session.send({op: "front"});
}
addEventListener("focus", front);
addEventListener("online", front);
document.addEventListener("visibilitychange", () => {
  session.updateLive();
  front();
  awake();
});

route();
if (session.paired) session.connect();
