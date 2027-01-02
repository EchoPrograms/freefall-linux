// Tasks, notepad, the control pad of companion and independent mode, and the file viewer.

import {session, PICTURE, picturesOf, wordsOf} from "./session.js";
import {$, askCard, composer, drawStage, el, icon, marked, name_, set, toast, zoomable} from "./ui.js";
import {chip, go, padWatches} from "./main.js";

const waiting = () => !session.connected ? session.connecting ? "Connecting…" : "Not connected" : !session.barUp ? "Waiting for the assistant" : "";

// --- tasks

const word = state => state.charAt(0).toUpperCase() + state.slice(1);

/** As a shape and in words, not by colour alone. */
function state(node, task) {
  const mark = {done: "✓", failed: "✕", waiting: "?", stopped: "■"}[task.state] ?? "▸";
  // a finished command says its state itself
  const words = task.meta.includes(" · " + task.state) ? task.meta : word(task.state) + " · " + task.meta;
  set(node, mark + "  " + words);
  node.classList.toggle("error", task.state === "failed");
}

export function tasks() {
  const list = $("#task-list"), items = $("#task-items"), scroll = $("#task-scroll");
  const rows = new Map();
  let open = "", follow = true, box;
  scroll.onscroll = () => follow = scroll.scrollTop + scroll.clientHeight >= scroll.scrollHeight - 48;

  function lists() {
    for (const [id, row] of rows) if (!session.taskList.some(t => t.id === id)) {
      row.remove();
      rows.delete(id);
    }
    session.taskList.forEach((t, i) => {
      let row = rows.get(t.id);
      if (!row) {
        row = el("button", {className: "task", onclick: () => go({s: "tasks", task: t.id})},
          el("span", {className: "name one-line"}), el("span", {className: "small"}), el("span", {className: "small one-line"}));
        rows.set(t.id, row);
      }
      if (list.children[i] !== row) list.insertBefore(row, list.children[i] ?? null);
      const [name, about, line] = row.children;
      set(name, t.name);
      state(about, t);
      // the state is said above already
      const said = word(t.state);
      set(line, t.line === said ? "" : t.line.startsWith(said + " · ") ? t.line.slice(said.length + 3) : t.line);
    });
  }

  /** The bar's chat with its picture lines made pictures again, and what was just sent. */
  function entries() {
    const out = [], ours = s => { for (const p of s.pictures) out.push({who: "picture", text: p.url}); };
    for (const e of session.chat) {
      const n = picturesOf(e.text);
      if (e.who !== "user" || !n) {
        out.push(e);
        continue;
      }
      let words = wordsOf(e.text);
      const sent = session.sent.findLast(s => s.task === open && s.text === words && s.pictures.length === n);
      if (sent) ours(sent);
      else words = `${words}\n${n} picture${n === 1 ? "" : "s"}`.trim();
      out.push({who: "user", text: words});
    }
    for (const s of session.sent) if (!s.shown && s.task === open) {
      ours(s);
      out.push({who: "user", text: s.text});
    }
    return out.filter(e => e.text);
  }

  /** Nodes of unchanged entries stay, and with them a selection in them. */
  function chat() {
    let at = 0;
    for (const e of entries()) {
      const key = e.who + "\n" + e.text;
      let found = [...items.children].findIndex((n, i) => i >= at && n.dataset.key === key);
      if (found >= 0) while (found-- > at) items.children[at].remove();
      else {
        const node = e.who === "picture" ? el("img", {className: "thumb sent", src: e.text, alt: "Picture"}) : el("div", {className: `said ${e.who}`});
        if (e.who !== "picture") marked(node, e.text, {marks: e.who === "agent", links: e.who !== "user"});
        node.dataset.key = key;
        items.insertBefore(node, items.children[at] ?? null);
      }
      at++;
    }
    while (items.children.length > at) items.lastChild.remove();
    if (follow) scroll.scrollTop = scroll.scrollHeight;
  }

  return {
    render(entry) {
      if (entry.s !== "tasks") return;
      if (entry.task !== open) {
        open = entry.task;
        items.replaceChildren();
        follow = true;
      }
      if (open && session.chat && !session.chat.length) return history.back(); // the task is gone
      box ??= composer($("#task-composer"), "Message this task", () => {
        follow = true;
        session.tell(session.taskDraft(open));
      });
      box.input.maxLength = 3500; // the bar keeps 4000 with the picture lines
      const task = session.taskList?.find(t => t.id === open);
      set($("#tasks-title"), open ? task?.name ?? "Task" : "Tasks");
      const wrong = waiting() || ((open ? session.chat : session.taskList) == null ? "Loading tasks…"
        : !open && !session.taskList.length ? "No tasks" : "");
      set($("#tasks-message"), wrong);
      $("#tasks-message").hidden = !wrong;
      list.hidden = !!wrong || !!open;
      $("#task-chat").hidden = !!wrong || !open;
      if (wrong) return;
      if (!open) return lists();
      if (task) {
        state($("#task-about"), task);
        set($("#task-line"), task.state === "working" || task.state === "starting" ? task.line : "");
      }
      const agent = session.chat[0].who !== "output";
      $("#task-composer").hidden = !agent;
      box.bind(session.taskDraft(open));
      box.update(true, false);
      chat();
    },
  };
}

// --- notepad

export function notes() {
  const list = $("#note-list"), rows = new Map();
  return {
    render(entry) {
      if (entry.s !== "notes") return;
      const wrong = waiting() || (session.locked ? "The laptop is locked. Unlock it to see its screen and files."
        : !session.notes ? "Loading notes…" : !session.notes.length ? "No notes yet" : "");
      set($("#notes-message"), wrong);
      $("#notes-message").hidden = !wrong;
      list.hidden = !!wrong;
      if (wrong) return;
      for (const [name, row] of rows) if (!session.notes.some(n => n.name === name)) {
        row.remove();
        rows.delete(name);
      }
      session.notes.forEach((note, i) => {
        let row = rows.get(note.name);
        if (!row) {
          row = el("article", {}, el("h3"), el("p", {className: "lines"}));
          rows.set(note.name, row);
        }
        if (list.children[i] !== row) list.insertBefore(row, list.children[i] ?? null);
        set(row.children[0], note.name);
        set(row.children[1], note.text);
      });
    },
  };
}

// --- the control pad

export function pad() {
  const root = $("#pad"), ask = askCard($("#pad-ask")), canvas = $("#pad-stage canvas"), input = $("#pad-input");
  let plans = null, answered = "", kind = "companion";
  const flag = key => {
    if (kind === "independent") {
      if (key === "mic") return session.sound.recording;
      if (key === "standby") return session.standby;
      if (key === "sound") return session.soundOn;
    }
    return session.laptop[key] === true;
  };
  function laptop(what, to) {
    if (kind !== "independent") session.send({op: "laptop", [what]: to});
    else if (what === "sound") session.setSound(to);
    else if (to === "off") session.micOff();
    else if (to === "standby") session.micDown();
    else if (session.sound.recording) session.send({op: "mic", on: true});
    else session.micOn();
  }
  for (const button of root.querySelectorAll("[data-do]")) button.onclick = () => session.send({op: "do", name: button.dataset.do});
  $("#pad-lock").onclick = () => session.send({op: "lock"});
  $("#pad-override").onclick = () => session.send({op: "override", on: !session.override});
  $("#pad-screen").onclick = () => session.send({op: "screen", on: session.screen === false});
  $("#pad-standby").onclick = () => laptop("mic", flag("standby") ? "on" : "standby");
  $("#pad-mic").onclick = () => laptop("mic", flag("mic") ? "off" : "on");
  $("#pad-voice").onclick = () => laptop("sound", !flag("sound"));
  $("#pad-new").onclick = () => session.newConversation();
  $("#pad-stop").onclick = () => session.halt();
  $("#pad-notes").onclick = () => go({s: "notes"});
  $("#pad-tasks").onclick = () => go({s: "tasks", task: ""});
  $("#pad-live").onclick = () => {
    if (kind === "independent") return padWatches(!session.liveOn);
    if (!session.liveOn) padWatches(true);
    go({s: "viewer", stage: true});
  };
  $("#pad-type").onsubmit = e => {
    e.preventDefault();
    if (!session.sayStay(input.value)) return;
    input.value = "";
    input.blur();
  };

  session.stageWatchers.add(() => {
    const visible = !root.hidden && kind === "independent" && session.liveOn && session.connected && !session.locked
      && session.barUp && !session.lastError && drawStage(canvas);
    $("#pad-stage").hidden = !visible;
    $("#pad-words").hidden = visible;
  });

  function usage() {
    const now = JSON.stringify(session.plans);
    if (now === plans) return;
    plans = now;
    $("#plans").replaceChildren(...session.plans.map(p => el("div", {className: "plan", title: p.text},
      el("span", {className: "one-line", textContent: p.name}), ...[[p.fiveHour, "5 h"], [p.week, "Week"]].map(([left, label]) => {
        const bar = el("meter", {min: 0, max: 100, value: Math.max(0, left)});
        bar.className = left <= 10 ? "low" : left <= 25 ? "warn" : "";
        const words = `${label} ${left < 0 ? "–" : left + "%"} left`;
        bar.setAttribute("aria-label", `${p.name} ${words}`);
        return el("span", {className: "small"}, el("span", {textContent: words}), bar);
      }))));
  }

  return {
    render(entry) {
      if (entry.s !== "companion" && entry.s !== "independent") return;
      kind = entry.s;
      const up = session.connected && session.barUp, free = up && !session.locked, independent = kind === "independent";
      name_($("#pad-close"), independent ? "Leave independent mode" : "Leave companion mode");
      let wrong = waiting();
      if (!session.connected && session.notice) wrong += "\n" + session.notice;
      set($("#pad-notice"), wrong);
      $("#pad-locked").hidden = !(up && session.locked);
      set($("#pad-status"), up ? session.laptop.status || (independent ? "Independent mode" : "Companion mode")
        : session.connected ? "Waiting for the assistant" : "Not connected");
      set($("#pad-error"), session.lastError);
      set($("#pad-heard"), session.lastHeard ? "You: " + session.lastHeard : "");
      if (answered !== session.lastAnswer) {
        answered = session.lastAnswer;
        marked($("#pad-answer"), answered);
        $("#pad-words").scrollTop = $("#pad-words").scrollHeight;
      }
      ask();
      for (const button of root.querySelectorAll("#pad-lock, #pad-live, #pad-new, #pad-stop, #pad-notes, #pad-tasks, #pad-send, #pad-input"))
        button.disabled = !up;
      for (const button of root.querySelectorAll("[data-do]")) button.disabled = !free;
      chip($("#pad-override"), session.override, session.override ? "Override on" : "Override");
      $("#pad-override").disabled = !up;
      const known = independent || Object.keys(session.laptop).length > 0, on = flag("mic"), rests = flag("standby");
      const face = (id, drawing, label, lit, enabled) => {
        const button = $(id);
        icon(button, drawing);
        name_(button, label);
        if (lit !== null) button.setAttribute("aria-pressed", lit);
        button.disabled = !enabled;
      };
      face("#pad-mic", on ? "mic" : "micOff", on ? "Mute mic" : "Unmute mic", up && on && !rests, up && known);
      face("#pad-standby", "standby", rests ? "End standby" : "Standby", up && rests, up && (on || rests));
      face("#pad-voice", flag("sound") ? "voice" : "voiceOff", flag("sound") ? "Mute voice" : "Unmute voice", null, up && known);
      const volume = typeof session.laptop.volume === "number", muted = flag("muted");
      set($("#pad-volume"), !volume ? "Sound" : muted ? "Muted" : Math.round(session.laptop.volume) + "%");
      face("#pad-mute", "soundOff", muted ? "Unmute laptop sound" : "Mute laptop sound", volume && muted, free && volume);
      for (const button of root.querySelectorAll('[data-do^="volume"]')) button.disabled = !(free && volume);
      set($("#pad-playing"), session.laptop.playing || "Music");
      const plays = session.laptop.plays;
      face("#pad-play", plays === true ? "pause" : "play", plays === true ? "Pause" : "Play", null, free && typeof plays === "boolean");
      for (const button of root.querySelectorAll('[data-do$="track"]')) button.disabled = !(free && typeof plays === "boolean");
      const dark = session.screen === false;
      face("#pad-screen", dark ? "screenOff" : "screen", dark ? "Screen off, turn on" : "Screen on, turn off", null, up && session.screen !== null);
      $("#pad-live").setAttribute("aria-pressed", independent && session.liveOn);
      usage();
    },
  };
}

// --- a received file, or the stage with live updates

export function viewer() {
  const content = $("#viewer-content");
  let shown = null, canvas = null, item = null, page = "";
  session.stageWatchers.add(() => {
    if (!canvas) return;
    const comes = session.liveOn && session.connected && !session.locked; // the next picture is on its way
    if (!drawStage(canvas) && !comes) {
      canvas = null;
      history.back();
    }
  });

  $("#mono").onclick = e => {
    const on = e.target.getAttribute("aria-pressed") !== "true";
    e.target.setAttribute("aria-pressed", on);
    content.querySelector("pre")?.classList.toggle("mono", on);
  };
  $("#save").onclick = () => item && el("a", {href: item.url, download: item.text}).click();
  const shareable = () => {
    const files = item && [new File([item.blob], item.text, {type: item.mime})];
    return files && navigator.canShare?.({files}) ? files : null;
  };
  $("#share").onclick = () => navigator.share({files: shareable()}).catch(e => { if (e.name !== "AbortError") toast("It could not be shared."); });

  function other() {
    content.replaceChildren(el("div", {className: "pad"}, el("p", {className: "lines",
      textContent: `${item.text}\n${Math.ceil(item.blob.size / 1024)} kB\n${item.mime}\nThis file cannot be shown.`})));
  }

  async function file() {
    if (item.mime.startsWith("image/")) {
      const image = el("img", {src: item.url, alt: item.text, draggable: false, onerror: other});
      const box = el("div", {className: "fill"}, image);
      content.replaceChildren(box);
      zoomable(box, image);
    } else if (item.mime === "text/plain") {
      const pre = el("pre", {className: "scroll", tabIndex: 0});
      content.replaceChildren(pre);
      $("#mono").hidden = false;
      $("#mono").setAttribute("aria-pressed", "false");
      pre.textContent = await item.blob.text();
    } else if (item.mime === "text/html") {
      const colour = name => getComputedStyle(document.documentElement).getPropertyValue("--" + name);
      const style = '<meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><style>'
        + `html,body{background:${colour("background")}!important;overflow-wrap:break-word;font-family:system-ui,sans-serif}`
        + `*{color:${colour("text")}!important;background-color:transparent!important;border-color:${colour("border")}!important}`
        + `a,a *{color:${colour("accent-text")}!important}img{max-width:100%;height:auto}</style>`;
      // No scripts, no network (the page's own policy holds for a blob: frame), nothing of this page.
      const frame = el("iframe", {title: item.text});
      frame.setAttribute("sandbox", "");
      frame.src = page = URL.createObjectURL(new Blob([await item.blob.text(), style], {type: "text/html;charset=utf-8"}));
      content.replaceChildren(frame);
    } else if (item.mime === "application/pdf" && navigator.pdfViewerEnabled) {
      content.replaceChildren(el("iframe", {title: item.text, src: item.url}));
    } else other();
  }

  return {
    show(entry) {
      const key = entry && (entry.stage ? "stage" : entry.id);
      if (key === shown) return;
      shown = key;
      canvas = item = null;
      if (page) URL.revokeObjectURL(page);
      page = "";
      content.replaceChildren();
      if (!entry) return;
      $("#mono").hidden = true;
      $("#save").hidden = !!entry.stage;
      if (entry.stage) {
        set($("#viewer-title"), session.liveOn ? "Live view of the laptop screen" : "Laptop stage");
        $("#share").hidden = true;
        canvas = el("canvas");
        const box = el("div", {className: "fill"}, canvas);
        content.replaceChildren(box);
        zoomable(box, canvas);
        return;
      }
      item = session.items.find(i => i.id === entry.id) ?? null;
      if (!item) return history.back();
      set($("#viewer-title"), item.text);
      $("#share").hidden = !shareable();
      file();
    },
    render() {},
  };
}
