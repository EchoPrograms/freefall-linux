// The state of the connection, the conversation and the stage: Session.java of the Android app, in a browser.

import {Link} from "./link.js";
import {Gate, Sound} from "./audio.js";

export const PICTURES = 4, PICTURE = "Picture from the user: ";
const PAUSE = 5000; // ms. What is said sooner than that belongs to the same message
const MIMES = /^[a-z0-9.+-]+\/[a-z0-9.+-]+$/;

const store = {
  get: (key, fallback = null) => localStorage.getItem("freefall." + key) ?? fallback,
  set: (key, value) => value === null ? localStorage.removeItem("freefall." + key) : localStorage.setItem("freefall." + key, value),
};

const str = (m, key, most = 500) => {
  const v = m[key];
  if (typeof v !== "string") return "";
  return v.length <= most ? v : v.slice(0, most) + "…";
};
const percent = (m, key) => typeof m[key] === "number" ? Math.max(0, Math.min(100, Math.round(m[key]))) : -1;
const objects = (list, most) => Array.isArray(list) ? list.filter(o => o && typeof o === "object").slice(0, most) : [];
const models = list => objects(list, 100).filter(o => str(o, "id") && str(o, "label")).map(o => ({id: str(o, "id", 100), label: str(o, "label", 100)}));

export const wordsOf = entry => entry.split("\n").filter(l => !l.startsWith(PICTURE)).join("\n").trim();
export const picturesOf = entry => entry.split("\n").filter(l => l.startsWith(PICTURE)).length;

function deviceName() {
  const ua = navigator.userAgent;
  const browser = /Edg/.test(ua) ? "Edge" : /Firefox|FxiOS/.test(ua) ? "Firefox" : /Chrom|CriOS/.test(ua) ? "Chrome" : /Safari/.test(ua) ? "Safari" : "Browser";
  const system = /Android/.test(ua) ? "Android" : /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Windows/.test(ua) ? "Windows"
    : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "this device";
  return `${browser} on ${system}`;
}

const emptyDraft = () => ({text: "", pictures: [], loading: 0});

class Session {
  constructor() {
    this.link = null;
    this.watchers = new Set(); // told after every change
    this.stageWatchers = new Set(); // told when a picture changes
    this.toast = () => {};
    this.notify = () => {};
    this.sound = new Sound(() => this.changed());
    this.items = [];
    this.count = 0;
    this.draft = emptyDraft();
    this.taskDrafts = new Map();
    this.sent = []; // messages to a task, shown until the bar's chat has them
    this.openTaskId = "";
    this.watching = this.noting = false;
    this.pad = null; // "companion" or "independent" while the control pad is open
    this.computer = false;
    this.monitor = "";
    this.liveOn = false;
    this.notice = "";
    this.pairing = this.denied = this.codeSent = false;
    this.pendingCode = null;
    this.notesClosed = 0;
    this.notesOpened = 0;
    this.web = null;
    this.lost();
  }

  changed() {
    if (this.waits) return;
    this.waits = true;
    queueMicrotask(() => {
      this.waits = false;
      for (const watcher of this.watchers) watcher();
    });
  }

  stageChanged() { for (const watcher of this.stageWatchers) watcher(); }

  get token() { return store.get("token"); }
  get paired() { return !!this.token && store.get("wanted") === "true"; }
  get connecting() { return !!this.link && !this.connected; }
  get halts() { return this.busy || this.sound.speaking; }
  get speechSpeed() { return Number(store.get("speechSpeed", 100)) || 100; }
  get soundOn() { return store.get("sound") !== "false"; }

  setToken(token) {
    store.set("token", token);
    store.set("wanted", "true");
  }

  setSpeechSpeed(percent) {
    store.set("speechSpeed", percent);
    if (this.connected) this.sendSound();
  }

  sendSound() { this.send({op: "sound", on: this.soundOn, speechSpeed: this.speechSpeed}); }

  setSound(on) {
    store.set("sound", on);
    if (!on) this.sound.hush();
    this.sendSound();
    this.changed();
  }

  send(message) { this.link?.send(message); }

  connect() {
    this.link?.close();
    this.notice = "";
    this.denied = false;
    const link = this.link = new Link(() => this.hello(), {
      json: m => { if (link === this.link) this.event(m); },
      audio: pcm => { if (link === this.link) this.sound.play(pcm); },
      file: (header, bytes) => { if (link === this.link) this.file(header, bytes); },
      down: again => {
        if (link !== this.link) return;
        if (!again) this.link = null;
        this.lost();
        if (!again) this.forgetTasks();
        this.notice = `No connection to ${location.host}. Check that Tailscale is on, on both devices, and that the laptop is plugged in and awake.`;
        this.changed();
      },
    });
    link.retry = !!this.token;
    this.changed();
  }

  hello() {
    const m = {op: "hello", version: 1, device: deviceName()};
    if (this.token) m.token = this.token;
    else if (this.pendingCode) {
      m.code = this.pendingCode;
      this.pendingCode = null;
    }
    return m;
  }

  sendCode(code) {
    this.pendingCode = code;
    this.notice = "";
    this.denied = false;
    this.codeSent = true;
    // the laptop may have closed the first connection while the user typed
    if (this.link?.ws?.readyState === WebSocket.OPEN && this.link.pairing) this.link.send(this.hello());
    else this.connect();
    this.changed();
  }

  drop(bye) {
    this.link?.close(bye);
    this.link = null;
    this.lost();
    this.forgetTasks();
  }

  forgetTasks() { this.taskList = this.chat = this.notes = null; }

  noUsage() {
    this.fiveHour = this.week = -1;
    this.usage = "";
  }

  noModels() {
    this.guideModels = [];
    this.agentModels = [];
    this.guideSelected = this.agentSelected = this.model = "";
  }

  noBarState() {
    this.noUsage();
    this.noModels();
    this.micLost ||= this.sound.recording;
    this.micOff();
    this.busy = this.barMic = this.standby = false;
    this.askId = null;
    this.openHeard = this.openAnswer = null;
    this.status = this.line = "";
    this.working = this.tasks = 0;
    this.screen = null;
    this.override = false;
    this.laptop = {};
    this.plans = [];
    this.back = this.ink = null;
  }

  lost() {
    this.noBarState();
    this.connected = this.atLaptop = false;
    this.barUp = true;
    this.live = null;
    this.monitors = [];
    this.shown = "";
    this.locked = false;
    this.lastHeard ??= "";
    this.lastAnswer ??= "";
    this.lastError ??= "";
    this.stageChanged?.();
  }

  /** The task and the speech. */
  halt() {
    this.send({op: "stop"});
    this.sound.hush();
    this.changed();
  }

  disconnect(forgetLaptop) {
    this.drop(true);
    this.liveOn = this.micLost = false;
    this.pairing = this.denied = this.codeSent = false;
    this.notice = "";
    store.set("wanted", "false");
    if (forgetLaptop) {
      store.set("token", null);
      this.items = [];
      this.draft = emptyDraft();
      this.taskDrafts.clear();
      this.sent = [];
    }
    this.changed();
  }

  // --- what the bar forgets with each connection

  askAgain() {
    if (this.watching) this.askTasks();
    if (this.noting) this.send({op: "notes", on: true});
    if (this.pad) this.send({op: "companion", on: true, independent: this.pad === "independent"});
  }

  watchNotes(on) {
    if (on === this.noting) return;
    this.noting = on;
    this.send({op: "notes", on});
  }

  watchTasks(on, id) {
    if (on === this.watching && (!on || id === this.openTaskId)) return;
    if (on && id !== this.openTaskId) this.chat = null;
    if (on) this.openTaskId = id;
    this.watching = on;
    this.askTasks();
  }

  askTasks() {
    this.send({op: "tasks", on: this.watching});
    this.send({op: "task", id: this.watching ? this.openTaskId : ""});
  }

  /** Voice and microphone are at the laptop from now on. Told before ours goes off, so that the laptop's goes on in its place. */
  setPad(kind) {
    if (kind === this.pad) return;
    const had = this.pad;
    this.pad = kind;
    if (had && !kind) {
      this.laptop = {};
      this.plans = [];
      this.send({op: "companion", on: false});
    }
    if (!kind) return;
    if (kind === "companion") this.micLost = false;
    this.lastHeard = this.lastAnswer = this.lastError = "";
    this.send({op: "companion", on: true, independent: kind === "independent"});
    if (kind === "companion") this.micOff();
  }

  // --- the laptop's screen

  askLive() {
    if (document.hidden || !(this.computer || this.liveOn)) return;
    this.send(this.computer ? {op: "live", on: true, fast: true, ...this.monitor && {monitor: this.monitor}} : {op: "live", on: true});
  }

  /** wanted changed: computer mode, the live button, the monitor or the page's visibility. */
  updateLive() {
    this.live = null;
    if (!document.hidden && (this.computer || this.liveOn)) this.askLive();
    else this.send({op: "live", on: false});
    this.stageChanged();
    this.changed();
  }

  setLive(on) {
    if (on === this.liveOn) return;
    this.liveOn = on;
    this.updateLive();
  }

  setComputer(on) {
    if (on === this.computer) return;
    this.computer = on;
    this.updateLive();
  }

  setMonitor(name) {
    this.monitor = name;
    this.updateLive();
  }

  get backing() { return this.live ?? this.back; }

  // --- the microphone

  async micOn() {
    if (!this.connected) return false;
    this.resting = false;
    this.send({op: "mic", on: true, speechSpeed: this.speechSpeed});
    return this.openMic();
  }

  async openMic() {
    const gate = this.standby ? new Gate(pcm => this.link?.sendAudio(pcm)) : null;
    const sink = gate ? pcm => gate.pass(pcm) : pcm => this.link?.sendAudio(pcm);
    const fail = text => {
      this.micOff();
      this.send({op: "mic", on: false});
      this.error(text);
    };
    try {
      await this.sound.startMic(sink, () => fail("The microphone could not be started."));
    } catch (e) {
      fail(e.name === "NotAllowedError" ? "Allow the microphone for this page in the browser's settings."
        : e.name === "NotSupportedError" ? "This browser gives this page no microphone." : "The microphone could not be started.");
      return false;
    }
    this.changed();
    return true;
  }

  /** The microphone button while it is on: first standby, then off. */
  micDown() {
    if (this.standby || this.resting || !this.connected) return this.micOff();
    this.resting = true;
    this.send({op: "mic", on: true, standby: true}); // the laptop decides, its state comes back
  }

  micOff() {
    if (!this.sound.recording) return;
    this.sound.stopMic();
    this.send({op: "mic", on: false});
    this.changed();
  }

  // --- messages

  add(type, fields) {
    const item = {id: ++this.count, type, text: "", done: true, version: 0, ...fields};
    this.items.push(item);
    if (this.items.length > 300) URL.revokeObjectURL(this.items.shift().url);
    return item;
  }

  error(text) {
    this.add("error", {text});
    this.lastError = text;
    this.toast(text);
    this.changed();
  }

  /** Scaled to at most 2048 px and turned upright, as a JPEG. */
  async attach(draft, files) {
    const images = [...files].filter(f => f.type.startsWith("image/")), room = PICTURES - draft.pictures.length - draft.loading;
    if (images.length > room) this.toast("A message takes at most 4 pictures.");
    for (const file of images.slice(0, Math.max(0, room))) {
      draft.loading++;
      this.changed();
      const name = `picture-${++this.count}.jpg`;
      try {
        const read = await createImageBitmap(file, {imageOrientation: "from-image"});
        const scale = Math.min(1, 2048 / Math.max(read.width, read.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(read.width * scale));
        canvas.height = Math.max(1, Math.round(read.height * scale));
        const paint = canvas.getContext("2d");
        paint.fillStyle = "#fff"; // a JPEG has no transparency
        paint.fillRect(0, 0, canvas.width, canvas.height);
        paint.drawImage(read, 0, 0, canvas.width, canvas.height);
        read.close();
        const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", 0.85));
        draft.pictures.push({name, blob, bytes: new Uint8Array(await blob.arrayBuffer()), url: URL.createObjectURL(blob)});
      } catch {
        this.toast("A picture could not be read.");
      }
      draft.loading--;
      this.changed();
    }
  }

  sendPictures(pictures) {
    for (const p of pictures) this.link.sendFile({kind: "picture", mime: "image/jpeg", name: p.name}, p.bytes);
  }

  ready(draft) { return this.connected && !draft.loading && !!(draft.text.trim() || draft.pictures.length); }

  /** The main screen's message. False, and everything stays where it is, while it cannot go. */
  say(draft) {
    if (!this.ready(draft)) return false;
    this.said(draft.text.trim(), draft.pictures, false);
    draft.text = "";
    draft.pictures = [];
    this.changed();
    return true;
  }

  /** Typed on the control pad: keep the chosen audio route. */
  sayStay(text) {
    if (!this.connected || !this.barUp || !text.trim()) return false;
    this.said(text.trim(), [], this.pad !== "independent");
    this.changed();
    return true;
  }

  said(text, pictures, stay) {
    const m = {op: "say", text, speechSpeed: this.speechSpeed};
    if (stay) m.stay = true;
    if (pictures.length) {
      this.sendPictures(pictures);
      m.pictures = pictures.length;
    }
    this.send(m);
    for (const p of pictures) this.add("sent", {text: p.name, mime: "image/jpeg", blob: p.blob, url: p.url});
    if (text) {
      this.add("user", {text});
      this.typed = this.lastHeard = text;
      this.lastAnswer = this.lastError = "";
    }
    this.openHeard = this.spoken = null;
  }

  taskDraft(id) {
    if (!this.taskDrafts.has(id)) this.taskDrafts.set(id, emptyDraft());
    return this.taskDrafts.get(id);
  }

  times(text, pictures) {
    return (this.chat ?? []).filter(e => e.who === "user" && wordsOf(e.text) === text && picturesOf(e.text) === pictures).length;
  }

  tell(draft) {
    if (!this.ready(draft) || !this.barUp || !this.openTaskId) return false;
    const s = {task: this.openTaskId, text: draft.text.trim(), pictures: draft.pictures, shown: false};
    s.before = this.times(s.text, s.pictures.length);
    this.sendPictures(s.pictures);
    this.send({op: "tell", id: s.task, text: s.text, pictures: s.pictures.length});
    this.sent.push(s);
    if (this.sent.length > 50) this.sent.shift();
    draft.text = "";
    draft.pictures = [];
    this.changed();
    return true;
  }

  answer(yes) {
    if (!this.askId) return;
    this.send({op: "answer", id: this.askId, yes});
    this.answered = true;
    this.changed();
  }

  newConversation() {
    this.send({op: "clear"});
    this.items = [];
    this.openHeard = this.openAnswer = this.spoken = null;
    this.lastHeard = this.lastAnswer = this.lastError = "";
    this.changed();
  }

  selectModel(scope, id) { if (this.connected && this.barUp) this.send({op: "model", scope, id}); }

  /** What would be a message from a person, while the page is out of sight. */
  tellHidden(text) { if (document.hidden && !this.atLaptop) this.notify(text); }

  // --- from the laptop

  async file(header, bytes) {
    const link = this.link, kind = str(header, "kind");
    let mime = str(header, "mime", 100).toLowerCase();
    if (!MIMES.test(mime)) mime = "application/octet-stream";
    const blob = new Blob([bytes], {type: mime});
    if (kind === "stage" || kind === "live") {
      const picture = await createImageBitmap(blob).catch(() => null);
      if (link !== this.link) return;
      if (kind === "live") {
        if ((this.computer || this.liveOn) && !this.locked && picture) {
          this.live = picture;
          this.stageChanged(); // draws it
          if (!this.drawn) {
            this.drawn = true;
            this.changed();
          }
        }
        this.send({op: "seen"});
      } else if (picture) {
        this[str(header, "part") === "back" ? "back" : "ink"] = picture;
        this.stageChanged();
        this.changed();
      }
    } else if (kind === "file" || kind === "snapshot") {
      let name = str(header, "name", 200).split(/[/\\]/).pop().replace(/[\x00-\x1f\x7f]/g, "").replace(/^\.+/, "") || "file";
      if (kind === "snapshot" && !name.includes(".")) name = name.replaceAll(":", ".") + ".jpg";
      const item = this.add(kind === "file" ? "file" : "snapshot", {text: name, mime, blob, url: URL.createObjectURL(blob)});
      if (item.type === "file") this.toOpen = item;
      this.changed();
    }
  }

  event(m) {
    switch (m.ev) {
      case "welcome": {
        if (str(m, "token", 200)) store.set("token", m.token);
        store.set("wanted", "true"); // a denied code cleared it
        this.link.retry = !!this.token;
        this.connected = true;
        this.pairing = this.denied = this.codeSent = false;
        this.notice = "";
        this.locked = m.locked === true;
        this.sendSound();
        if (!document.hidden) this.send({op: "front"});
        this.askLive();
        this.askAgain();
        break;
      }
      case "pair":
        this.pairing = true;
        break;
      case "denied": {
        const forget = m.forget === true;
        this.drop(false);
        this.pairing = this.codeSent && !forget; // after a refused code the next one is tried, on a new connection
        this.codeSent = false;
        if (forget) store.set("token", null);
        store.set("wanted", "false");
        this.notice = str(m, "reason");
        this.denied = true;
        break;
      }
      case "lock":
        this.locked = m.locked === true;
        if (this.locked) {
          this.live = null;
          this.stageChanged();
        }
        break;
      case "error":
        this.error(str(m, "text"));
        this.tellHidden(str(m, "text"));
        return;
      case "bar":
        this.barUp = m.up === true;
        if (!this.barUp) {
          this.noBarState();
          this.stageChanged();
        } else {
          this.sendSound();
          this.askAgain();
        }
        break;
      case "web":
        this.web = {on: m.on === true, running: m.running === true, port: Number(m.port), url: str(m, "url"),
          browsers: Number(m.browsers) || 0, error: str(m, "error")};
        // The app moved: this page has to move with it, and its pairing goes along.
        if (this.web.running && location.port && Number.isInteger(this.web.port) && String(this.web.port) !== location.port && this.token) {
          const to = `https://${location.hostname}:${this.web.port}/#token=${encodeURIComponent(this.token)}`;
          this.drop(false);
          location.replace(to);
          return;
        }
        break;
      case "monitors":
        this.monitors = Array.isArray(m.items) ? m.items.filter(n => typeof n === "string").slice(0, 16) : [];
        this.shown = str(m, "shown");
        break;
      case "state": {
        const took = this.barMic;
        this.barMic = m.mic === true;
        this.name = str(m, "name", 100);
        this.status = str(m, "status", 100);
        this.model = str(m, "model", 100);
        this.line = str(m, "line");
        this.busy = m.busy === true;
        this.working = Number(m.working) || 0;
        this.tasks = Number(m.tasks) || 0;
        this.screen = typeof m.screen === "boolean" ? m.screen : null;
        this.override = m.override === true;
        if (took && !this.barMic) this.micOff(); // only when it turns false
        this.atLaptop = m.here === true;
        if (this.atLaptop) this.micLost = false;
        else if (this.micLost) {
          this.micLost = false; // it was on when the connection broke
          this.micOn();
        }
        const rests = this.barMic && m.standby === true;
        if (rests !== this.standby) {
          this.standby = rests;
          this.resting = false;
          if (this.sound.recording) this.openMic();
        }
        break;
      }
      case "models":
        this.guideModels = models(m.guide);
        this.agentModels = models(m.agent);
        this.guideSelected = str(m, "guideSelected");
        this.agentSelected = str(m, "agentSelected");
        break;
      case "usage":
        this.fiveHour = percent(m, "fiveHour");
        this.week = percent(m, "week");
        this.usage = str(m, "text", 300);
        break;
      case "heard": {
        const text = str(m, "text", 20000), final = m.final === true;
        if (final && !this.openHeard && text === this.typed) {
          this.typed = null; // the echo of what was typed
          return;
        }
        if (!this.openHeard) {
          this.lastAnswer = this.lastError = "";
          const goesOn = this.spoken && performance.now() - this.spokenAt < PAUSE;
          this.before = goesOn ? this.spoken.text + " " : "";
          this.openHeard = this.spoken = goesOn ? this.spoken : this.add("user", {done: false});
        }
        this.openHeard.text = this.before + text;
        this.openHeard.done = final || !!this.before; // else it would turn grey again
        this.openHeard.version++;
        this.lastHeard = this.openHeard.text;
        if (final) {
          this.openHeard = null;
          this.spokenAt = performance.now();
        }
        break;
      }
      case "text": {
        this.openAnswer ??= this.add("answer", {done: false});
        this.openAnswer.text = str(m, "text", 100000);
        this.openAnswer.done = m.done === true;
        this.openAnswer.version++;
        this.lastAnswer = this.openAnswer.text;
        if (this.openAnswer.done) {
          this.tellHidden(this.openAnswer.text);
          this.openAnswer = null;
        }
        break;
      }
      case "ask":
        this.askId = str(m, "id");
        this.askText = str(m, "text", 2000);
        this.answered = false;
        this.tellHidden(this.askText);
        break;
      case "asked":
        if (str(m, "id") === this.askId) this.askId = null;
        break;
      case "hush":
        this.sound.hush();
        return;
      case "stage":
        if (m.back !== true) this.back = null;
        if (m.ink !== true) this.ink = null;
        this.stageChanged();
        break;
      case "tasks":
        this.taskList = objects(m.items, 200).map(o => ({id: str(o, "id"), name: str(o, "name", 200), state: str(o, "state", 20),
          meta: str(o, "meta", 200), line: str(o, "line")}));
        break;
      case "task":
        if (str(m, "id") !== this.openTaskId) return;
        this.chat = objects(m.chat, 100).map(o => ({who: str(o, "who", 10), text: str(o, "text", 20000)}));
        for (const s of this.sent)
          if (!s.shown && s.task === this.openTaskId) s.shown = this.times(s.text, s.pictures.length) > s.before;
        break;
      case "companion":
        this.laptop = m;
        break;
      case "plans":
        this.plans = objects(m.items, 4).map(o => ({name: str(o, "name", 40), fiveHour: percent(o, "fiveHour"), week: percent(o, "week"),
          text: str(o, "text", 300)}));
        break;
      case "notes":
        this.notes = objects(m.items, 200).map(o => ({name: str(o, "name", 200), text: str(o, "text", 100000)}));
        break;
      case "notepad":
        if (m.on === true) this.notesOpened++;
        else this.notesClosed++;
        break;
      default:
        return;
    }
    this.changed();
  }
}

export const session = new Session();
