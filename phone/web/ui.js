// Small DOM helpers and the parts that more than one screen has. Text from the laptop only ever goes in with textContent.

import {session, PICTURES} from "./session.js";

// Path data of the Android app's drawables; keyboard is the one addition.
const ICONS = {
  attach: "M3,4h18v16H3zM5,6v12h14V6zM6,16l4,-5l3,3.500l2,-2.500l3,4zM15,7.500a1.500,1.500 0,1 1,0 3a1.500,1.500 0,0 1,0 -3z",
  back: "M20,11H7.800l5.600,-5.600L12,4l-8,8l8,8l1.400,-1.400L7.800,13H20z",
  brighter: "M12,12m-5,0a5,5 0,1 1,10 0a5,5 0,1 1,-10 0z M11,1h2v3h-2z M11,20h2v3h-2z M1,11h3v2h-3z M20,11h3v2h-3z M4.2,2.8l2.1,2.1l-1.4,1.4l-2.1,-2.1z M19.8,2.8l1.4,1.4l-2.1,2.1l-1.4,-1.4z M4.9,17.7l1.4,1.4l-2.1,2.1l-1.4,-1.4z M19.1,17.7l2.1,2.1l-1.4,1.4l-2.1,-2.1z",
  close: "M6.400,5L12,10.600L17.600,5L19,6.400L13.400,12l5.600,5.600L17.600,19L12,13.400L6.400,19L5,17.600L10.600,12L5,6.400z",
  dimmer: "M12,7a5,5 0,1 0,0 10a5,5 0,1 0,0 -10z M12,9a3,3 0,1 1,0 6a3,3 0,1 1,0 -6z M11,2.5h2v2h-2z M11,19.5h2v2h-2z M2.5,11h2v2h-2z M19.5,11h2v2h-2z",
  fullscreen: "M7,14H5v5h5v-2H7z M5,10h2V7h3V5H5z M17,17h-3v2h5v-5h-2z M14,5v2h3v3h2V5z",
  keyboard: "M2,5h20v14H2zM4,7v10h16V7zM5,8h2v2H5zM8,8h2v2H8zM11,8h2v2h-2zM14,8h2v2h-2zM17,8h2v2h-2zM5,11h2v2H5zM8,11h2v2H8zM11,11h2v2h-2zM14,11h2v2h-2zM17,11h2v2h-2zM8,14h8v2H8z",
  left: "M15.4,7.4L14,6l-6,6l6,6l1.4,-1.4L10.8,12z",
  live: "M3,4h18v13H3zM5,6v9h14V6zM8,18.500h8v2H8zM10.500,7.700l4.500,2.800l-4.500,2.800z",
  lock: "M18,8h-1V6c0,-2.76 -2.24,-5 -5,-5S7,3.24 7,6v2H6c-1.1,0 -2,0.9 -2,2v10c0,1.1 0.9,2 2,2h12c1.1,0 2,-0.9 2,-2V10c0,-1.1 -0.9,-2 -2,-2z M9,6c0,-1.66 1.34,-3 3,-3s3,1.34 3,3v2H9z M12,17a2,2 0,1 1,0 -4a2,2 0,1 1,0 4z",
  louder: "M2,9v6h4l5,5V4L6,9z M16,8h2v3h3v2h-3v3h-2v-3h-3v-2h3z",
  menu: "M12,4a2,2 0,1 1,0 4a2,2 0,0 1,0 -4zM12,10a2,2 0,1 1,0 4a2,2 0,0 1,0 -4zM12,16a2,2 0,1 1,0 4a2,2 0,0 1,0 -4z",
  message: "M20,2H4C2.900,2 2,2.900 2,4v18l4,-4h14c1.100,0 2,-0.900 2,-2V4C22,2.900 21.100,2 20,2z",
  mic: "M12,14a3,3 0,0 0,3 -3V5a3,3 0,0 0,-6 0v6a3,3 0,0 0,3 3zM17,11a5,5 0,0 1,-10 0H5a7,7 0,0 0,6 6.92V21h2v-3.08A7,7 0,0 0,19 11z",
  micOff: "M19,11h-1.700c0,0.740 -0.160,1.430 -0.430,2.050l1.230,1.230c0.560,-0.980 0.900,-2.090 0.900,-3.280zM14.980,11.170c0,-0.060 0.020,-0.110 0.020,-0.170V5c0,-1.660 -1.340,-3 -3,-3S9,3.340 9,5v0.180l5.980,5.990zM4.270,3L3,4.270l6.010,6.010V11c0,1.660 1.330,3 2.990,3 0.220,0 0.440,-0.030 0.650,-0.080l1.660,1.660c-0.710,0.330 -1.500,0.520 -2.310,0.520 -2.760,0 -5.300,-2.100 -5.300,-5.100H5c0,3.410 2.720,6.230 6,6.720V21h2v-3.280c0.910,-0.130 1.770,-0.450 2.540,-0.900L19.730,21 21,19.730 4.270,3z",
  new: "M20,2H4c-1.1,0 -2,0.9 -2,2v18l4,-4h14c1.1,0 2,-0.9 2,-2V4c0,-1.1 -0.9,-2 -2,-2z M17,11h-4v4h-2v-4H7V9h4V5h2v4h4z",
  next: "M6,6v12l8.5,-6z M16,6h2v12h-2z",
  notes: "M5,2h14v20H5zM7,4v16h10V4zM9,7h6v2H9zM9,11h6v2H9zM9,15h4v2H9z",
  pause: "M6,5h4v14h-4z M14,5h4v14h-4z",
  play: "M8,5v14l11,-7z",
  previous: "M18,6v12l-8.5,-6z M6,6h2v12h-2z",
  quieter: "M2,9v6h4l5,5V4L6,9z M13,11h8v2h-8z",
  right: "M8.6,16.6L10,18l6,-6l-6,-6l-1.4,1.4L13.2,12z",
  save: "M11,3h2v9.200l3.600,-3.600L18,10l-6,6l-6,-6l1.400,-1.400l3.600,3.600zM4,18h16v2H4z",
  screen: "M2,4h20v13H2zM4,6v9h16V6zM6,8h12v5H6zM8,18.500h8v2H8z",
  screenOff: "M2,4h20v13H2zM4,6v9h16V6zM8,18.500h8v2H8z M3.400,2l18.600,18.600l-1.400,1.400L2,3.400z",
  send: "M3,20L21,12L3,4v6l12,2l-12,2z",
  share: "M12,2l5,5l-1.400,1.400L13,5.800V15h-2V5.800L8.400,8.400L7,7zM5,11h3v2H7v7h10v-7h-1v-2h3v11H5z",
  snapshot: "M9,4L7.5,6H3v14h18V6h-4.500L15,4zM12,9a4,4 0,1 1,0 8a4,4 0,0 1,0 -8z",
  soundOff: "M16.500,12c0,-1.770 -1.020,-3.290 -2.500,-4.030v2.210l2.450,2.450c0.030,-0.200 0.050,-0.410 0.050,-0.630zM19,12c0,0.940 -0.200,1.820 -0.540,2.640l1.510,1.510C20.630,14.910 21,13.500 21,12c0,-4.280 -2.990,-7.860 -7,-8.770v2.060c2.890,0.860 5,3.540 5,6.710zM4.270,3L3,4.270 7.730,9H3v6h4l5,5v-6.730l4.250,4.250c-0.670,0.520 -1.420,0.930 -2.250,1.180v2.060c1.380,-0.310 2.630,-0.950 3.690,-1.810L19.730,21 21,19.730l-9,-9L4.270,3zM12,4L9.910,6.090 12,8.180V4z",
  sound: "M3,9v6h4l5,5V4L7,9H3zM16.500,12c0,-1.770 -1.020,-3.290 -2.500,-4.030v8.050c1.480,-0.730 2.500,-2.250 2.500,-4.020zM14,3.230v2.060c2.890,0.860 5,3.540 5,6.710s-2.110,5.850 -5,6.710v2.060c4.010,-0.910 7,-4.490 7,-8.770s-2.990,-7.860 -7,-8.770z",
  standby: "M12.3,3a9,9 0,1 0,8.7 11.3a7,7 0,0 1,-8.7 -11.3z",
  stop: "M6,6h12v12H6z",
  tasks: "M9,5h12v2h-12z M9,11h12v2h-12z M9,17h12v2h-12z M3,4.5h3v3h-3z M3,10.5h3v3h-3z M3,16.5h3v3h-3z",
  voiceOff: "M5,9a4,4 0,1 1,8 0a4,4 0,1 1,-8 0z M9,15c-2.7,0 -8,1.3 -8,4v2h16v-2c0,-2.7 -5.3,-4 -8,-4z M15.4,6l1.4,-1.4l2.1,2.1l2.1,-2.1l1.4,1.4l-2.1,2.1l2.1,2.1l-1.4,1.4l-2.1,-2.1l-2.1,2.1l-1.4,-1.4l2.1,-2.1z",
  voice: "M5,9a4,4 0,1 1,8 0a4,4 0,1 1,-8 0z M9,15c-2.7,0 -8,1.3 -8,4v2h16v-2c0,-2.7 -5.3,-4 -8,-4z M16.8,5.4l-1.7,1.7c0.8,1.2 0.8,2.7 0,3.9l1.7,1.7c2,-2 2,-5.1 0,-7.3z M20.1,2l-1.6,1.6c2.8,3 2.8,7.6 0,10.8L20.1,16c3.9,-3.9 3.9,-10 0,-14z",
  window: "M3,3h13v13h-13z M5,7v7h9v-7z M18,8h3v13h-13v-3h2v1h9v-9h-1z",
};

export const $ = (selector, root = document) => root.querySelector(selector);

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

export function icon(button, name) {
  if (button.dataset.shown === name) return;
  button.dataset.shown = name;
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", ICONS[name]);
  path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  button.replaceChildren(svg);
}

export function iconButton(name, label, onclick) {
  const button = el("button", {type: "button", className: "icon", onclick});
  icon(button, name);
  name_(button, label);
  return button;
}

/** The label of a button that shows only a drawing. */
export function name_(button, label) {
  if (button.title === label) return;
  button.title = label;
  button.setAttribute("aria-label", label);
}

export function set(node, text) { if (node.textContent !== text) node.textContent = text; }

const MARKS = /\*\*(?=\S)(.+?)\*\*|`([^`\n]+)`/g, LINKS = /https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]'}]/g;

function linked(parent, text) {
  let from = 0;
  for (const m of text.matchAll(LINKS)) {
    parent.append(text.slice(from, m.index), el("a", {href: m[0], target: "_blank", rel: "noopener noreferrer", textContent: m[0]}));
    from = m.index + m[0].length;
  }
  parent.append(text.slice(from));
}

/** The two marks that models use in short answers, **bold** and `code`, and links once the text is complete. */
export function marked(node, text, {marks = true, links = true} = {}) {
  node.replaceChildren();
  const plain = (parent, t) => links ? linked(parent, t) : parent.append(t);
  let from = 0;
  for (const m of marks ? text.matchAll(MARKS) : []) {
    plain(node, text.slice(from, m.index));
    const part = el(m[1] !== undefined ? "strong" : "code");
    plain(part, m[1] ?? m[2]);
    node.append(part);
    from = m.index + m[0].length;
  }
  plain(node, text.slice(from));
}

let toastTimer;
export function toast(text) {
  const box = $("#toast");
  // A modal dialog lies above everything else, so the toast goes into it.
  (document.querySelector("dialog[open]") ?? document.fullscreenElement ?? document.body).append(box);
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.hidden = true, 5000);
}

/** The text field with its pictures and buttons. bind(draft) says whose. */
export function composer(root, hint, submit, extra = []) {
  let draft, shown = "";
  const strip = el("div", {className: "strip", hidden: true});
  const input = el("textarea", {rows: 1, placeholder: hint, enterKeyHint: "send"});
  input.setAttribute("aria-label", hint);
  const attach = iconButton("attach", "Add picture", () => {
    const files = $("#files");
    files.value = "";
    files.onchange = () => session.attach(draft, files.files);
    files.click();
  });
  const send = iconButton("send", "Send", () => submit());
  attach.classList.add("round");
  send.classList.add("round");
  for (const b of extra) b.classList.add("round");
  root.classList.add("composer");
  root.replaceChildren(strip, el("div", {className: "compose"}, attach, input, ...extra, send));
  const grow = () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight + 2, 120) + "px";
  };
  input.oninput = () => {
    draft.text = input.value;
    grow();
    session.changed();
  };
  input.onkeydown = e => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    submit();
  };
  input.onpaste = e => {
    if (!e.clipboardData.files.length) return;
    e.preventDefault();
    session.attach(draft, e.clipboardData.files);
  };
  root.ondragover = e => e.preventDefault();
  root.ondrop = e => {
    e.preventDefault();
    session.attach(draft, e.dataTransfer.files);
  };
  return {
    input,
    bind(d) { draft = d; },
    blank: () => !draft.text.trim() && !draft.pictures.length,
    update(up, stops) {
      if (input.value !== draft.text) {
        input.value = draft.text;
        grow();
      }
      const now = draft.pictures.map(p => p.url).join() + "|" + draft.loading;
      if (now !== shown) {
        shown = now;
        strip.hidden = !draft.pictures.length && !draft.loading;
        const of = draft;
        strip.replaceChildren(...draft.pictures.map((p, i) => el("div", {className: "chosen"}, el("img", {src: p.url, alt: p.name}),
          iconButton("close", `Remove picture ${i + 1}`, () => {
            of.pictures = of.pictures.filter(other => other !== p);
            session.changed();
          }))), ...draft.loading ? [el("span", {className: "small", textContent: "Adding…"})] : []);
      }
      icon(send, stops ? "stop" : "send");
      name_(send, stops ? "Stop" : "Send");
      send.disabled = !(up && (stops || !this.blank() && !draft.loading));
      attach.disabled = draft.pictures.length + draft.loading >= PICTURES;
    },
  };
}

/** The open yes or no question, there only while there is one. */
export function askCard(root) {
  const question = el("p", {}), no = el("button", {textContent: "No", onclick: () => session.answer(false)}),
    yes = el("button", {className: "primary", textContent: "Yes", onclick: () => session.answer(true)});
  question.setAttribute("aria-live", "assertive");
  root.classList.add("ask");
  root.replaceChildren(question, el("div", {className: "answers"}, no, yes));
  root.hidden = true;
  return () => {
    set(question, session.askId ? session.askText : "");
    root.hidden = !session.askId;
    no.disabled = yes.disabled = !session.connected || session.answered;
  };
}

/** What lies under the drawings, and the drawings, on one canvas. False: there is nothing. */
export function drawStage(canvas) {
  const back = session.backing, ink = session.ink, base = back ?? ink;
  if (!base) return false;
  if (canvas.width !== base.width || canvas.height !== base.height) {
    canvas.width = base.width;
    canvas.height = base.height;
  }
  const paint = canvas.getContext("2d");
  paint.clearRect(0, 0, canvas.width, canvas.height);
  if (back) paint.drawImage(back, 0, 0);
  if (ink) paint.drawImage(ink, 0, 0, canvas.width, canvas.height);
  return true;
}

/** Pinch and pan of `target` inside `box`, as a CSS transform, so that its bounding box stays true. */
export function zoomer(box, target) {
  let scale = 1, x = 0, y = 0;
  const apply = () => {
    // The picture may not leave the box further than it is larger than it.
    const most = (size, room) => Math.max(0, (size * scale - room) / 2);
    const mx = most(target.offsetWidth, box.clientWidth), my = most(target.offsetHeight, box.clientHeight);
    x = Math.max(-mx, Math.min(mx, x));
    y = Math.max(-my, Math.min(my, y));
    target.style.transform = scale === 1 && !x && !y ? "" : `translate(${x}px,${y}px) scale(${scale})`;
  };
  return {
    /** Two fingers went from (a, b) to (c, d). */
    pinch(a, b, c, d) {
      const mid = (p, q) => ({x: (p.x + q.x) / 2, y: (p.y + q.y) / 2}), span = (p, q) => Math.hypot(p.x - q.x, p.y - q.y) || 1;
      const from = mid(a, b), to = mid(c, d), next = Math.max(1, Math.min(8, scale * span(c, d) / span(a, b)));
      const rect = box.getBoundingClientRect(), cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2, factor = next / scale;
      x = to.x - cx - (from.x - cx - x) * factor;
      y = to.y - cy - (from.y - cy - y) * factor;
      scale = next;
      apply();
    },
    pan(dx, dy) {
      x += dx;
      y += dy;
      apply();
    },
    at(factor, px, py) {
      const p = {x: px, y: py - 1}, q = {x: px, y: py + 1};
      this.pinch(p, q, {x: px, y: py - factor}, {x: px, y: py + factor});
    },
    reset() {
      scale = 1;
      x = y = 0;
      apply();
    },
    get scale() { return scale; },
  };
}

/** For the viewer: pinch, drag, wheel and double click zoom a picture. */
export function zoomable(box, target) {
  const zoom = zoomer(box, target), fingers = new Map();
  box.classList.add("zoomable");
  box.onpointerdown = e => {
    box.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  };
  box.onpointermove = e => {
    const old = fingers.get(e.pointerId);
    if (!old) return;
    const now = {x: e.clientX, y: e.clientY};
    if (fingers.size === 2) {
      const other = [...fingers].find(([id]) => id !== e.pointerId)[1];
      zoom.pinch(old, other, now, other);
    } else if (fingers.size === 1) zoom.pan(now.x - old.x, now.y - old.y);
    fingers.set(e.pointerId, now);
  };
  box.onpointerup = box.onpointercancel = e => fingers.delete(e.pointerId);
  box.onwheel = e => {
    e.preventDefault();
    zoom.at(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY);
  };
  box.ondblclick = e => zoom.scale > 1 ? zoom.reset() : zoom.at(2.5, e.clientX, e.clientY);
}
