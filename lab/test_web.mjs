// The web app in a headless Chromium against lab/web_desk.py. Nothing real is touched.
// Run: node lab/test_web.mjs        Screenshots go to a temp folder that is printed at the end.

import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import {createServer} from "node:net";
import {tmpdir} from "node:os";
import {join} from "node:path";

const here = new URL(".", import.meta.url).pathname;
const profile = mkdtempSync(join(tmpdir(), "freefall-chromium-")), shots = mkdtempSync(join(tmpdir(), "freefall-web-shots-"));
const children = [];
const sleep = ms => new Promise(done => setTimeout(done, ms));
const killer = setTimeout(() => fail(new Error("the test took too long")), 150000);

async function fail(error) {
  console.error(error);
  await finish(1);
}
async function finish(code) {
  clearTimeout(killer);
  for (const child of children) child.kill("SIGTERM");
  await sleep(500);
  for (const child of children) if (child.exitCode === null) child.kill("SIGKILL");
  rmSync(profile, {recursive: true, force: true});
  process.exit(code);
}
process.on("unhandledRejection", fail);
process.on("uncaughtException", fail);

async function until(what, check, ms = 8000) {
  const end = Date.now() + ms;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() > end) {
      await shot("failed").catch(() => {});
      throw new Error("timed out: " + what + " (see " + shots + ")");
    }
    await sleep(40);
  }
}

// --- the pretend laptop and the browser

const desk = spawn("/usr/bin/python3", [join(here, "web_desk.py")], {stdio: ["ignore", "pipe", "inherit"]});
children.push(desk);
const info = JSON.parse(await new Promise((done, no) => {
  let text = "";
  desk.stdout.on("data", d => { text += d; if (text.includes("\n")) done(text.split("\n")[0]); });
  desk.on("exit", code => no(new Error("web_desk.py ended with " + code)));
}));
const lines = name => existsSync(join(info.root, name)) ? readFileSync(join(info.root, name), "utf8").trim().split("\n").filter(Boolean).map(JSON.parse) : [];
const bar = op => lines("bar.log").filter(e => e.op === op);
const hands = () => lines("hands");

const chrome = spawn("/usr/bin/chromium", ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--ignore-certificate-errors",
  "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--no-first-run", "--disable-gpu", "about:blank"], {stdio: "ignore"});
children.push(chrome);
const active = join(profile, "DevToolsActivePort");
await until("chromium", () => existsSync(active) && readFileSync(active, "utf8").includes("\n"));
const [debugPort, path] = readFileSync(active, "utf8").split("\n");
const socket = new WebSocket(`ws://127.0.0.1:${debugPort}${path}`);
await new Promise(done => socket.onopen = done);

let number = 0, sessionId;
const waiting = new Map(), problems = [];
socket.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id) {
    const [done, no] = waiting.get(m.id);
    waiting.delete(m.id);
    return m.error ? no(new Error(m.error.message)) : done(m.result);
  }
  const p = m.params;
  if (m.method === "Runtime.exceptionThrown") problems.push(p.exceptionDetails.exception?.description ?? p.exceptionDetails.text);
  if (m.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(p.type)) problems.push(p.args.map(a => a.value ?? a.description).join(" "));
  // The sandboxed file view refusing the script in the test file is what it is for.
  if (m.method === "Log.entryAdded" && p.entry.level === "error" && !/Blocked script execution/.test(p.entry.text)) problems.push(p.entry.text);
};
const cdp = (method, params = {}, session = sessionId) => new Promise((done, no) => {
  waiting.set(++number, [done, no]);
  socket.send(JSON.stringify({id: number, method, params, sessionId: session}));
});

const {targetId} = await cdp("Target.createTarget", {url: "about:blank"}, undefined);
sessionId = (await cdp("Target.attachToTarget", {targetId, flatten: true}, undefined)).sessionId;
for (const domain of ["Runtime", "Log", "Page", "DOM"]) await cdp(domain + ".enable");
await cdp("Emulation.setFocusEmulationEnabled", {enabled: true});

async function js(expression) {
  const r = await cdp("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true, userGesture: false});
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? expression);
  return r.result.value;
}
const q = s => JSON.stringify(s);
const visible = s => js(`(() => { const e = document.querySelector(${q(s)}); return !!e && e.getClientRects().length > 0; })()`);
const see = (s, ms) => until(s + " visible", () => visible(s), ms);
const textOf = s => js(`document.querySelector(${q(s)})?.textContent ?? ""`);
const rect = s => js(`(() => { const r = document.querySelector(${q(s)}).getBoundingClientRect(); return {x: r.x, y: r.y, width: r.width, height: r.height}; })()`);
const centre = async s => { const r = await rect(s); return {x: r.x + r.width / 2, y: r.y + r.height / 2}; };

async function mouse(type, p, button = "none", buttons = 0, more = {}) {
  await cdp("Input.dispatchMouseEvent", {type, x: p.x, y: p.y, button, buttons, clickCount: type === "mouseMoved" ? 0 : 1, ...more});
}
async function click(selector) {
  await see(selector);
  await js(`document.querySelector(${q(selector)}).scrollIntoView({block: "nearest"})`);
  const p = await centre(selector);
  await mouse("mousePressed", p, "left", 1);
  await mouse("mouseReleased", p, "left", 0);
}
async function choose(text) {
  await click("#menu");
  await see("#menu-dialog[open]");
  await js(`[...document.querySelectorAll("#menu-dialog button")].find(b => b.textContent.startsWith(${q(text)})).dataset.pick = "1"`);
  await click("#menu-dialog [data-pick]");
}
const CODES = {Enter: 13, Escape: 27, Tab: 9, ControlLeft: 17, ShiftLeft: 16, AltLeft: 18, KeyC: 67, KeyA: 65, Backspace: 8};
async function key(type, code, modifiers = 0) {
  const name = code.startsWith("Key") ? code.slice(3).toLowerCase() : code.replace(/(Left|Right)$/, "");
  await cdp("Input.dispatchKeyEvent", {type: type === "down" ? "rawKeyDown" : "keyUp", code, key: name, windowsVirtualKeyCode: CODES[code], modifiers,
    ...code === "Enter" && type === "down" && {type: "keyDown", text: "\r"}});
}
const press = async code => { await key("down", code); await key("up", code); };
const type = text => cdp("Input.insertText", {text});
async function say(text) {
  await click("#composer textarea");
  await type(text);
  await press("Enter");
}
async function size(width, height, mobile = false, scheme = "light") {
  await cdp("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile});
  await cdp("Emulation.setTouchEmulationEnabled", {enabled: mobile, maxTouchPoints: mobile ? 5 : 1});
  await cdp("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: scheme}]});
  await sleep(250);
}
async function shot(name) {
  const {data} = await cdp("Page.captureScreenshot", {format: "png"});
  writeFileSync(join(shots, name + ".png"), Buffer.from(data, "base64"));
}
async function shots3(name) {
  for (const [w, h, mobile, scheme, tag] of [[390, 844, true, "light", "phone-light"], [390, 844, true, "dark", "phone-dark"], [1440, 900, false, "light", "desk"]]) {
    await size(w, h, mobile, scheme);
    await sleep(200);
    await shot(`${name}-${tag}`);
  }
}
const back = () => js("history.back()");
const locked = on => on ? mkdirSync(join(info.root, "proc/999999"), {recursive: true}) : rmSync(join(info.root, "proc/999999"), {recursive: true, force: true});

// --- pairing

await size(1440, 900);
await cdp("Page.navigate", {url: info.url + "/"});
await see("#connect");
await sleep(500);
assert.equal(lines("log").filter(l => l[0] === "notify-send").length, 0, "an unpaired browser must not connect by itself");
await shots3("setup");
await size(1440, 900);
await click("#connect");
await see("#code");
await click("#code");
await type(info.code);
await click("#connect");
await see("#main");
await until("the bar", async () => (await textOf("#status")).includes("Claude Haiku"));
const token = await js(`localStorage.getItem("freefall.token")`);
assert.ok(token);

// --- a message, a streamed answer, the marks

await say("hello there");
await until("answer", async () => (await textOf(".said.answer")).includes("for more."));
assert.equal(await textOf(".said.answer strong"), "hello there");
assert.equal(await textOf(".said.answer code"), "ls");
assert.equal(await js(`document.querySelector(".said.answer a").href`), "https://example.org/");
assert.equal(bar("say").at(-1).text, "hello there");
assert.equal(bar("sound").at(-1).on, true);

// --- a picture

await click("#composer .icon[title='Add picture']");
const {root} = await cdp("DOM.getDocument");
const {nodeId} = await cdp("DOM.querySelector", {nodeId: root.nodeId, selector: "#files"});
await js(`(async () => { const c = new OffscreenCanvas(4000, 1000); c.getContext("2d").fillRect(0, 0, 900, 900);
  const data = new DataTransfer(); data.items.add(new File([await c.convertToBlob()], "wide.png", {type: "image/png"}));
  const input = document.querySelector("#files"); input.files = data.files; input.dispatchEvent(new Event("change")); })()`);
await see(".chosen img");
await say("look at this");
await until("picture", () => bar("picture").length);
assert.deepEqual([bar("picture")[0].format, bar("picture")[0].width, bar("picture")[0].height], ["JPEG", 2048, 512]);
await until("say with a picture", () => bar("say").at(-1).pictures === 1);

// --- the microphone, standby and speech

await click("#composer .icon[title='Turn microphone on']");
await until("sound from the microphone", () => bar("audio").length > 10);
assert.ok(bar("audio").every(a => a.size === 1280), "40 ms frames of 16 kHz s16le");
const since = bar("audio").length, started = Date.now();
await sleep(1000);
const rate = (bar("audio").length - since) * 40 / (Date.now() - started);
assert.ok(rate > 0.8 && rate < 1.2, "real time: " + rate);
await click("#composer .icon[title='Go on standby']");
await until("standby", () => bar("mic").some(m => m.standby));
await click("#composer .icon[title='Turn microphone off']");
await until("mic off", () => bar("mic").at(-1).on === false);
await say("speech");
await until("speaking", () => js(`import("/session.js").then(m => m.session.sound.speaking)`));
await click("#composer .icon[title='Stop']");
await until("quiet", () => js(`import("/session.js").then(m => !m.session.sound.speaking)`));
assert.equal(bar("stop").length, 1);

// --- a question, an error, the stage

await say("ask me");
await see("#ask-place .primary");
await shots3("ask");
await size(1440, 900);
await click("#ask-place .primary");
await until("answered", () => bar("answer").at(-1)?.yes === true);
await until("question gone", async () => !(await visible("#ask-place .primary")));
await say("error");
await until("error", async () => (await textOf(".said.error")).includes("web search"));
await say("stage");
await see("#stage");
await shots3("main");
await size(1440, 900);
await click("#stage");
await see("#viewer canvas");
await back();
await see("#main");

// --- usage, model, speed, override, screen

await click("#names");
await see("#pick-dialog[open]");
await js(`[...document.querySelectorAll("#pick-body button")][1].dataset.pick = "1"`);
await click("#pick-body [data-pick]");
await until("model", () => bar("model").at(-1)?.id === "terra");
await click("#override");
await until("override", () => bar("override").at(-1)?.on === true);
await click("#override");
await click("#screen");
await until("screen", () => bar("screen").at(-1)?.on === false);
await click("#screen");
await click("#menu");
await shot("menu");
await js(`document.querySelector("#menu-dialog").close()`);

// --- a file opens by itself, without running its scripts

await say("file please");
await see("#viewer iframe");
assert.equal(await textOf("#viewer-title"), "notes.md");
await sleep(300);
await shot("viewer");
await back();
await see("#main");

await say("pdf please");
await see("#viewer iframe, #viewer-content p");
await sleep(1500);
await shot("viewer-pdf");
await back();
await see("#main");

// --- tasks and a task message

await choose("Tasks");
await see(".task");
await shots3("tasks");
await size(1440, 900);
await click(".task");
await see("#task-composer textarea");
await click("#task-composer textarea");
await type("Also the old ones");
await press("Enter");
await until("tell", () => bar("tell").at(-1)?.text === "Also the old ones" && bar("tell").at(-1).id === "a1");
await until("in the chat", async () => (await textOf("#task-items")).includes("Also the old ones"));
await shot("task");
await back();
await see(".task");
await back();
await see("#main");
await until("tasks off", () => bar("tasks").at(-1).on === false);

// --- notes and the control pads

await choose("Notepad");
await see("#note-list article");
assert.ok((await textOf("#note-list")).includes("Mail to Bo"));
await back();
await until("notes off", () => bar("notes").at(-1).on === false);

await choose("Companion mode");
await see("#pad-mic");
await until("the laptop's state", async () => (await textOf("#pad-playing")).includes("Holocene"));
assert.equal(bar("companion").at(-1).independent, false);
await shots3("companion");
await size(844, 390, true);
await shot("companion-landscape");
await size(360, 640, true);
await shot("companion-small");
await size(1440, 900);
await click('[data-do="volume up"]');
await until("volume", () => bar("do").at(-1)?.name === "volume up");
await click("#pad-mic");
await until("laptop mic", () => bar("laptop").at(-1)?.mic === "off");
await click("#pad-input");
await type("play something");
await press("Enter");
await until("stays at the laptop", () => bar("say").at(-1).stay === true);
const liveOn = () => js(`import("/session.js").then(m => m.session.liveOn)`);
await click("#pad-live");
await see("#viewer canvas");
await back();
await see("#pad-mic");
assert.equal(await liveOn(), false, "the pad's live view ends with it");
await back();
await see("#main");
await until("pad left", () => bar("companion").at(-1).on === false);
await choose("Independent mode");
await until("independent", () => bar("companion").at(-1).independent === true);
await click("#pad-live");
await see("#pad-stage canvas");
await back();
await see("#main");

// --- unlocking with the password

locked(true);
await see("#locked");
await click("#locked .unlock");
await see("#password");
assert.equal(await js(`document.querySelector("#password").type + " " + document.querySelector("#password").autocomplete`), "password current-password");
await type("right");
await shot("unlock");
await press("Enter");
await until("typed on the laptop", () => hands().some(h => h.text === "right"));
await until("unlocked", async () => !(await visible("#locked")));
assert.equal(await js(`document.querySelector("#password").value + JSON.stringify(localStorage).includes("right")`), "false");

// --- computer mode with mouse and keyboard

await choose("Computer mode");
await see("#picture");
await until("the picture", () => js(`document.querySelector("#picture").width === 1920`));

await see("#side #composer");
await see("#monitor");
await sleep(600);
let picture = await rect("#picture");
assert.ok(Math.abs(picture.width / picture.height - 1.6) < 0.01, "keeps its ratio");
const point = (fx, fy) => ({x: picture.x + picture.width * fx, y: picture.y + picture.height * fy});
const since_ = () => { const n = hands().length; return () => hands().slice(n); };
const near = (event, fx, fy) => assert.ok(Math.abs(event.x - fx * 1919) <= 4 && Math.abs(event.y - fy * 1199) <= 4, `${event.x},${event.y} for ${fx},${fy}`);
const buttons = list => list.filter(h => h.op === "button").map(h => [h.code, h.down]);

let got = since_();
await mouse("mouseMoved", point(0.25, 0.75));
await mouse("mousePressed", point(0.25, 0.75), "left", 1);
await mouse("mouseReleased", point(0.25, 0.75), "left", 0);
await until("click", () => buttons(got()).length === 2);
near(got().find(h => h.op === "move"), 0.25, 0.75);
assert.deepEqual(buttons(got()), [[272, true], [272, false]]);

got = since_();
await mouse("mousePressed", point(0.5, 0.5), "right", 2);
await mouse("mouseReleased", point(0.5, 0.5), "right", 0);
await mouse("mousePressed", point(0.5, 0.5), "middle", 4);
await mouse("mouseReleased", point(0.5, 0.5), "middle", 0);
await until("other buttons", () => buttons(got()).length === 4);
assert.deepEqual(buttons(got()), [[273, true], [273, false], [274, true], [274, false]]);

got = since_();
await mouse("mousePressed", point(0.1, 0.1), "left", 1);
for (let i = 1; i <= 5; i++) await mouse("mouseMoved", point(0.1 + i * 0.08, 0.1 + i * 0.06), "left", 1);
await mouse("mouseReleased", point(0.5, 0.4), "left", 0);
await until("drag", () => buttons(got()).length === 2);
const drag = got(), release = drag.findIndex(h => h.op === "button" && !h.down);
near(drag.slice(0, release).findLast(h => h.op === "move"), 0.5, 0.4);

got = since_();
await mouse("mouseWheel", point(0.5, 0.5), "none", 0, {deltaX: 0, deltaY: 120});
for (let i = 0; i < 4; i++) await mouse("mouseWheel", point(0.5, 0.5), "none", 0, {deltaX: 0, deltaY: -30});
await until("wheel", () => got().filter(h => h.op === "scroll").length === 2);
assert.deepEqual(got().filter(h => h.op === "scroll").map(h => h.dy), [1, -1]);

got = since_();
await key("down", "ControlLeft", 2);
await key("down", "KeyC", 2);
await cdp("Input.dispatchKeyEvent", {type: "rawKeyDown", code: "KeyC", key: "c", modifiers: 2, autoRepeat: true});
await key("up", "KeyC", 2);
await key("up", "ControlLeft");
await press("Escape");
await press("Tab");
await until("keys", () => got().filter(h => h.op === "key").length === 8);
assert.deepEqual(got().filter(h => h.op === "key").map(h => [h.code, h.down]),
  [[29, true], [46, true], [46, false], [29, false], [1, true], [1, false], [15, true], [15, false]]);
assert.equal(await textOf("#keys-state"), "Keys: laptop");

// A modifier never stays held: not when its keyup is lost, not when the keyboard goes elsewhere.
got = since_();
await key("down", "ShiftLeft", 8);
await press("KeyA"); // without the Shift flag: its keyup was lost
await until("synced", () => got().some(h => h.op === "key" && h.code === 42 && !h.down));
await key("down", "AltLeft", 1);
await click("#keys-state");
await until("released on blur", () => got().some(h => h.op === "key" && h.code === 56 && !h.down));
await until("state", async () => (await textOf("#keys-state")) === "Keys: here");
const count = hands().length;
await press("KeyA");
await sleep(300);
assert.equal(hands().length, count, "no keys without the focus");
await shot("computer-desk");
await cdp("Emulation.setEmulatedMedia", {features: [{name: "prefers-color-scheme", value: "dark"}]});
await shot("computer-desk-dark");
await size(2560, 1300);
await shot("computer-huge");
await size(1440, 900);
await click("#fold");
await until("folded", async () => !(await visible("#side")));
await click("#fold");
await see("#side");

// --- computer mode on a phone

await size(390, 844, true);
await until("the conversation is away", async () => !(await visible("#composer")));
await sleep(500);
picture = await rect("#picture");
assert.ok(Math.abs(picture.width - 384) < 3, "fills the width: " + picture.width);
const touch = (type, ...points) => cdp("Input.dispatchTouchEvent", {type, touchPoints: points.map((p, id) => ({x: p.x, y: p.y, id: p.id ?? id}))});
const tap = async p => { await touch("touchStart", p); await touch("touchEnd"); };

got = since_();
await tap(point(0.5, 0.5));
await until("tap", () => buttons(got()).length === 2);
near(got().find(h => h.op === "move"), 0.5, 0.5);
assert.deepEqual(buttons(got()), [[272, true], [272, false]]);
await sleep(500);

got = since_();
await tap(point(0.3, 0.3));
await tap({x: point(0.3, 0.3).x + 8, y: point(0.3, 0.3).y + 5});
await until("double tap", () => buttons(got()).length === 4);
assert.equal(new Set(got().filter(h => h.op === "move").map(h => h.x + "," + h.y)).size, 1, "both at one place");
await sleep(500);

got = since_();
await touch("touchStart", point(0.5, 0.5));
await sleep(650);
await touch("touchEnd");
await until("long press", () => buttons(got()).length === 2);
assert.deepEqual(buttons(got()), [[273, true], [273, false]]);

got = since_();
await touch("touchStart", point(0.2, 0.5));
await sleep(650);
await touch("touchMove", point(0.5, 0.5));
await touch("touchMove", point(0.7, 0.5));
await touch("touchEnd");
await until("touch drag", () => buttons(got()).length === 2);
assert.deepEqual(buttons(got()), [[272, true], [272, false]]);
near(got().find(h => h.op === "move"), 0.2, 0.5);
near(got().findLast(h => h.op === "move"), 0.7, 0.5);

got = since_();
await touch("touchStart", point(0.5, 0.8));
for (let i = 1; i <= 5; i++) await touch("touchMove", {x: point(0.5, 0.8).x, y: point(0.5, 0.8).y - i * 20});
await touch("touchEnd");
await until("swipe", () => got().some(h => h.op === "scroll"));
assert.ok(got().filter(h => h.op === "scroll").every(h => h.dy > 0) && !buttons(got()).length);

// Twice as large around the middle; a tap then means what is seen there.
const middle = point(0.5, 0.5), finger = (dx, id) => ({x: middle.x + dx, y: middle.y, id});
got = since_();
await touch("touchStart", finger(-50, 0), finger(50, 1));
await touch("touchMove", finger(-100, 0), finger(100, 1));
await touch("touchEnd");
await until("zoomed", async () => Math.abs((await rect("#picture")).width - picture.width * 2) < 20);
assert.equal(buttons(got()).length, 0);
const zoomed = await rect("#picture"), scale = zoomed.width / picture.width;
await sleep(500);
got = since_();
await tap({x: middle.x + 60, y: middle.y + 30});
await until("tap when zoomed", () => buttons(got()).length === 2);
near(got().find(h => h.op === "move"), 0.5 + 60 / (picture.width * scale), 0.5 + 30 / (picture.height * scale));
await shot("computer-phone-zoomed");

// The soft keyboard and the row of keys.
await click("#keyboard");
await see("#keys");
got = since_();
await type("hi é");
await until("text", () => got().some(h => h.text === "hi é"));
got = since_();
await press("Backspace");
await cdp("Input.dispatchKeyEvent", {type: "keyDown", code: "", key: "Unidentified", windowsVirtualKeyCode: 229});
await js(`document.execCommand("delete")`);
await until("backspace", () => got().filter(h => h.op === "key" && h.code === 14).length === 4);
got = since_();
await click('#keys [data-sticky="ControlLeft"]');
await type("c");
await until("sticky", () => got().filter(h => h.op === "key").length === 4);
assert.deepEqual(got().filter(h => h.op === "key").map(h => [h.code, h.down]), [[29, true], [46, true], [46, false], [29, false]]);
assert.ok(!got().some(h => h.op === "text"), "with a modifier it goes as a key");
assert.equal(await js(`document.querySelector('#keys [data-sticky="ControlLeft"]').getAttribute("aria-pressed")`), "false");
await shot("computer-phone");

locked(true);
await see("#computer-locked");
assert.equal(await js(`getComputedStyle(document.querySelector("#picture")).visibility`), "hidden");
await shot("computer-locked");
locked(false);
await until("picture again", () => js(`getComputedStyle(document.querySelector("#picture")).visibility === "visible"`));
await back();
await see("#main");
await until("live stopped", async () => !(await js(`import("/session.js").then(m => m.session.computer)`)));

// --- the web app moves to another port and the page with it

const other = await new Promise(done => {
  const probe = createServer().listen(0, "127.0.0.1", () => {
    const {port} = probe.address();
    probe.close(() => done(port));
  });
});
await size(390, 844, true);
await choose("Web app");
await see("#web-port");
await until("address", async () => (await textOf("#web-url")).includes(":" + info.port));
await shot("webapp");
await click("#web-port");
await js(`document.querySelector("#web-port").select()`);
await type(String(other));
await click("#web-form button");
await until("moved", () => js(`location.port === ${q(String(other))}`).catch(() => false));
await see("#main");
await until("still paired", async () => (await textOf("#status").catch(() => "")).includes("Claude Haiku"));
assert.equal(await js("location.hash"), "");
assert.equal(await js(`localStorage.getItem("freefall.token")`), token);
assert.equal(lines("log").filter(l => l[0] === "notify-send").length, 1, "only the first pairing showed a code");

// --- done

{
  await size(360, 640, true);
  await say("A long message so that the small phone has something to wrap around in the conversation");
  await until("answer", async () => (await textOf("#items")).includes("for more."));
  assert.ok(await js("document.documentElement.scrollWidth <= innerWidth"));
  await shot("small");
}
assert.deepEqual(problems, []);
console.log("ok. Screenshots in " + shots);
await finish(0);
