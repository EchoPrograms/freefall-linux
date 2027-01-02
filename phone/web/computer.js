// Computer mode: the laptop's screen, and this device's mouse, fingers and keys on it.

import {session} from "./session.js";
import {$, askCard, el, set, zoomer} from "./ui.js";

const BUTTONS = [[1, "left"], [2, "right"], [4, "middle"]]; // bits of PointerEvent.buttons
const MODIFIER = /^(Shift|Control|Alt|Meta)(Left|Right)$/;
const STICKY = {Ctrl: "ControlLeft", Alt: "AltLeft", Super: "MetaLeft", Shift: "ShiftLeft"};
// A soft keyboard gives characters. With a sticky modifier they must go as keys, by the US layout.
const PLAIN = {"-": "Minus", "=": "Equal", "[": "BracketLeft", "]": "BracketRight", ";": "Semicolon", "'": "Quote", "`": "Backquote",
  "\\": "Backslash", ",": "Comma", ".": "Period", "/": "Slash", " ": "Space"};
const codeOf = c => /^[a-z]$/i.test(c) ? "Key" + c.toUpperCase() : /^\d$/.test(c) ? "Digit" + c : PLAIN[c];
const FILL = "        "; // what the soft keyboard can delete

export function computer() {
  const root = $("#computer"), viewport = $("#viewport"), canvas = $("#picture"), soft = $("#soft"), keys = $("#keys");
  const ask = askCard($("#computer-ask"));
  const zoom = zoomer(viewport, canvas);
  const held = new Set(), pressed = new Set(), sticky = new Set();
  let active = false, pending = null, frame = 0, wheel = {x: 0, y: 0};
  const input = (kind, fields) => session.send({op: "input", kind, ...fields});

  // --- the picture

  function fit() {
    if (!canvas.width) return;
    const scale = Math.min(viewport.clientWidth / canvas.width, viewport.clientHeight / canvas.height);
    canvas.style.width = canvas.width * scale + "px";
    canvas.style.height = canvas.height * scale + "px";
    zoom.pan(0, 0); // back inside the box
  }
  new ResizeObserver(fit).observe(viewport);

  session.stageWatchers.add(() => {
    const live = active && session.live;
    canvas.style.visibility = live ? "" : "hidden";
    $("#waiting").hidden = !!live || session.locked;
    if (!live) return;
    if (canvas.width !== live.width || canvas.height !== live.height) {
      canvas.width = live.width;
      canvas.height = live.height;
      zoom.reset();
      fit();
    }
    canvas.getContext("2d").drawImage(live, 0, 0);
  });

  // --- the pointer

  const inside = e => {
    const r = canvas.getBoundingClientRect();
    return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
  };
  const at = e => {
    const r = canvas.getBoundingClientRect(), part = v => Math.max(0, Math.min(1, v));
    return {x: part((e.clientX - r.left) / r.width), y: part((e.clientY - r.top) / r.height)};
  };

  function flush() {
    cancelAnimationFrame(frame);
    frame = 0;
    if (pending) input("move", pending);
    pending = null;
  }
  /** One move per picture of this screen; the newest wins. */
  function move(position) {
    pending = position;
    frame ||= requestAnimationFrame(flush);
  }
  function button(name, down, position) {
    if (down === pressed.has(name)) return;
    flush();
    if (down) pressed.add(name);
    else pressed.delete(name);
    input("button", {button: name, down, ...position});
  }
  const buttons = (bits, position) => { for (const [bit, name] of BUTTONS) button(name, !!(bits & bit), position); };
  const click = (name, position) => {
    move(position);
    button(name, true, position);
    button(name, false, position);
  };

  // --- fingers

  const fingers = new Map();
  let gesture = null, start = null, timer = 0, scrolled = {x: 0, y: 0}, lastTap = null;

  function touchDown(e) {
    fingers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    clearTimeout(timer);
    if (fingers.size > 1) {
      button("left", false);
      gesture = "pinch";
      return;
    }
    gesture = inside(e) ? "wait" : "done";
    start = {x: e.clientX, y: e.clientY, position: at(e)};
    scrolled = {x: 0, y: 0};
    timer = setTimeout(() => {
      if (gesture !== "wait") return;
      gesture = "long";
      navigator.vibrate?.(20);
    }, 500);
  }

  function touchMove(e) {
    const old = fingers.get(e.pointerId), now = {x: e.clientX, y: e.clientY};
    if (!old) return;
    fingers.set(e.pointerId, now);
    if (gesture === "pinch" && fingers.size === 2) {
      const other = [...fingers].find(([id]) => id !== e.pointerId)[1];
      zoom.pinch(old, other, now, other);
      return;
    }
    const far = Math.hypot(now.x - start.x, now.y - start.y) > 10;
    if (gesture === "wait" && far) gesture = "scroll";
    if (gesture === "long" && far) {
      gesture = "drag";
      move(start.position);
      button("left", true, start.position);
    }
    if (gesture === "drag") move(at(e));
    if (gesture === "scroll") {
      // Like a touch screen: the content follows the finger.
      scrolled.x += old.x - now.x;
      scrolled.y += old.y - now.y;
      const dx = Math.trunc(scrolled.x / 40), dy = Math.trunc(scrolled.y / 40);
      scrolled.x -= dx * 40;
      scrolled.y -= dy * 40;
      if (dx || dy) input("scroll", {dx, dy, ...start.position});
    }
  }

  function touchUp(e, cancelled) {
    if (!fingers.delete(e.pointerId)) return;
    clearTimeout(timer);
    if (gesture === "drag") {
      move(at(e));
      button("left", false, at(e));
    } else if (!cancelled && gesture === "long") click("right", start.position);
    else if (!cancelled && gesture === "wait") {
      // The second tap of a double click goes where the first went: a finger is not that exact.
      const again = lastTap && e.timeStamp - lastTap.time < 400 && Math.hypot(start.x - lastTap.x, start.y - lastTap.y) < 30;
      const position = again ? lastTap.position : start.position;
      lastTap = again ? null : {time: e.timeStamp, x: start.x, y: start.y, position};
      click("left", position);
    }
    gesture = fingers.size ? "done" : null;
  }

  viewport.onpointerdown = e => {
    e.preventDefault(); // no text selection, no autoscroll, and a touch leaves the soft keyboard open
    if (session.locked) return;
    viewport.setPointerCapture(e.pointerId);
    if (e.pointerType === "touch") return touchDown(e);
    viewport.focus();
    syncModifiers(e);
    if (!inside(e)) return;
    move(at(e));
    buttons(e.buttons, at(e));
  };
  viewport.onpointermove = e => {
    if (e.pointerType === "touch") return touchMove(e);
    if (!pressed.size && !inside(e)) return;
    move(at(e));
    if (pressed.size) buttons(e.buttons, at(e)); // a second button does not come as pointerdown
  };
  viewport.onpointerup = e => {
    if (e.pointerType === "touch") return touchUp(e);
    if (!pressed.size) return;
    move(at(e));
    buttons(e.buttons, at(e));
  };
  viewport.onpointercancel = viewport.onlostpointercapture = e => {
    if (e.pointerType === "touch") return touchUp(e, true);
    buttons(0);
  };
  viewport.oncontextmenu = e => e.preventDefault();
  viewport.addEventListener("wheel", e => {
    e.preventDefault();
    const notches = delta => {
      if (e.deltaMode === 1) return delta / 3;
      if (e.deltaMode === 2) return delta;
      return Math.abs(delta) >= 100 && Math.abs(delta) <= 150 ? Math.sign(delta) : delta / 100; // one detent
    };
    const take = (key, delta) => {
      if (delta * wheel[key] < 0) wheel[key] = 0;
      wheel[key] += notches(delta);
      const whole = Math.trunc(wheel[key]);
      wheel[key] -= whole;
      return whole;
    };
    const dx = take("x", e.deltaX), dy = take("y", e.deltaY);
    if (dx || dy) input("scroll", {dx, dy, ...at(e)});
  }, {passive: false});

  // --- keys

  const down = code => {
    held.add(code);
    input("key", {key: code, down: true});
  };
  const up = code => { if (held.delete(code)) input("key", {key: code, down: false}); };

  function showSticky() {
    for (const b of keys.querySelectorAll("[data-sticky]")) b.setAttribute("aria-pressed", sticky.has(b.dataset.sticky));
  }
  /** Presses a key with the sticky modifiers and the given ones. stays: it is released by its keyup. */
  function tap(code, modifiers = [], stays = false) {
    const with_ = [...new Set([...sticky, ...modifiers])].filter(m => !held.has(m));
    with_.forEach(down);
    down(code);
    if (!stays) up(code);
    with_.reverse().forEach(up);
    sticky.clear();
    showSticky();
  }

  /** A modifier must never stay held: its keyup can get lost, for example to a shortcut of this computer. */
  function syncModifiers(e) {
    const altGraph = e.getModifierState("AltGraph");
    for (const name of ["Shift", "Control", "Alt"]) {
      if (e.getModifierState(name) || altGraph && name !== "Shift") continue;
      for (const code of [name + "Left", name + "Right"]) if (code !== e.code) up(code);
    }
  }

  function keydown(e) {
    // Soft keyboards name no code; what they type arrives as input.
    if (!e.code || e.code === "Unidentified" || e.isComposing) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.repeat) return; // the laptop repeats a held key itself
    syncModifiers(e);
    if (sticky.size && !MODIFIER.test(e.code)) tap(e.code, [], true);
    else down(e.code);
  }
  function keyup(e) {
    if (!e.code) return;
    e.preventDefault();
    up(e.code);
    if (e.code.startsWith("Meta")) for (const code of held) if (!MODIFIER.test(code)) up(code); // macOS drops their keyup
  }

  function release() {
    held.clear();
    pressed.clear();
    sticky.clear();
    showSticky();
    flush();
    input("release");
  }

  const typing = () => document.activeElement === viewport || document.activeElement === soft;
  function state() {
    const on = typing();
    set($("#keys-state"), on ? "Keys: laptop" : "Keys: here");
    $("#keys-state").classList.toggle("on", on);
    $("#keys-state").title = on ? "Keys go to the laptop. Press to keep them here." : "Press, or click the picture, to type on the laptop.";
  }
  for (const target of [viewport, soft]) {
    target.addEventListener("keydown", keydown);
    target.addEventListener("keyup", keyup);
    target.addEventListener("focus", state);
    target.addEventListener("blur", e => {
      if (e.relatedTarget !== viewport && e.relatedTarget !== soft && active) release();
      queueMicrotask(state);
    });
  }
  const leave = () => { if (active) release(); };
  addEventListener("blur", leave);
  addEventListener("pagehide", leave);
  document.addEventListener("visibilitychange", () => { if (document.hidden) leave(); });

  // --- the soft keyboard: whatever it does to the field's end is done to the laptop

  let last = FILL;
  function refill() {
    soft.value = last = FILL;
    soft.setSelectionRange(FILL.length, FILL.length);
  }
  soft.addEventListener("focus", refill);
  soft.addEventListener("compositionend", () => queueMicrotask(refill));
  soft.addEventListener("input", e => {
    const value = soft.value;
    let same = 0;
    while (same < last.length && same < value.length && last[same] === value[same]) same++;
    for (let i = same; i < last.length; i++) tap("Backspace");
    let added = value.slice(same);
    last = value;
    if (sticky.size && added) {
      const first = added[0], code = codeOf(first);
      if (code) {
        tap(code, first !== first.toLowerCase() ? ["ShiftLeft"] : []);
        added = added.slice(1);
      } else {
        sticky.clear();
        showSticky();
      }
    }
    added.split("\n").forEach((part, i) => {
      if (i) tap("Enter");
      if (part) input("text", {text: part});
    });
    if (!e.isComposing && (value.length < 4 || value.length > 40 || value.includes("\n"))) refill();
  });

  // --- the row of keys, and the bar's buttons

  /** A button that does not take the keyboard away. */
  const keeps = node => {
    node.onpointerdown = e => e.preventDefault();
    return node;
  };
  const key = (label, name, run) => {
    const b = keeps(el("button", {type: "button", textContent: label, onclick: run}));
    if (name) b.setAttribute("aria-label", name);
    return b;
  };
  keys.append(key("Esc", "Escape", () => tap("Escape")), key("Tab", "", () => tap("Tab")),
    ...Object.entries(STICKY).map(([label, code]) => {
      const b = key(label, "", () => {
        if (!sticky.delete(code)) sticky.add(code);
        showSticky();
      });
      b.dataset.sticky = code;
      b.setAttribute("aria-pressed", false);
      return b;
    }),
    key("←", "Left", () => tap("ArrowLeft")), key("↑", "Up", () => tap("ArrowUp")), key("↓", "Down", () => tap("ArrowDown")),
    key("→", "Right", () => tap("ArrowRight")), key("Del", "Delete", () => tap("Delete")),
    key("Ctrl+C", "", () => tap("KeyC", ["ControlLeft"])), key("Ctrl+V", "", () => tap("KeyV", ["ControlLeft"])));

  keeps($("#keyboard")).onclick = () => {
    const show = keys.hidden || document.activeElement !== soft;
    keys.hidden = !show;
    $("#keyboard").setAttribute("aria-pressed", show);
    if (show) soft.focus();
    else soft.blur();
  };
  keeps($("#keys-state")).onclick = () => {
    if (typing()) document.activeElement.blur();
    else viewport.focus();
  };
  $("#monitor").onchange = e => {
    session.setMonitor(e.target.value);
    viewport.focus();
  };
  $("#fullscreen").hidden = !document.fullscreenEnabled;
  keeps($("#fullscreen")).onclick = async () => {
    if (document.fullscreenElement) return document.exitFullscreen();
    await root.requestFullscreen().catch(() => {});
    navigator.keyboard?.lock?.().catch(() => {}); // Super, Alt+Tab and Ctrl+W reach the laptop
    viewport.focus();
  };
  document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement) navigator.keyboard?.unlock?.(); });

  return {
    fit,
    show(on) {
      if (on === active) return;
      if (!on) {
        release();
        active = false;
        document.activeElement?.blur();
        if (document.fullscreenElement) document.exitFullscreen();
        return;
      }
      active = true;
      keys.hidden = true;
      $("#keyboard").setAttribute("aria-pressed", false);
      zoom.reset();
      state();
      if (matchMedia("(pointer: fine)").matches) viewport.focus();
    },
    render() {
      if (!active) return;
      const locked = session.connected && session.locked;
      $("#computer-locked").hidden = !locked;
      if (locked && (held.size || pressed.size || sticky.size)) release();
      set($("#waiting"), session.connected ? "Waiting for the picture…" : session.connecting ? "Connecting…" : "Not connected");
      const select = $("#monitor");
      select.hidden = session.monitors.length < 2;
      if (select.dataset.items !== session.monitors.join()) {
        select.dataset.items = session.monitors.join();
        select.replaceChildren(...session.monitors.map(name => el("option", {value: name, textContent: name})));
      }
      select.value = session.shown;
      ask();
      if ($("#talk").offsetParent) $("#computer-ask").hidden = true; // the question is beside the picture already
    },
  };
}
