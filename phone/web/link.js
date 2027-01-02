// The connection to the laptop: phone/PROTOCOL.md's frames in binary WebSocket messages, pings and reconnecting.

const PING = 15000, IDLE = 45000;
const text = new TextEncoder(), utf = new TextDecoder();

export function frame(type, payload) {
  const out = new Uint8Array(5 + payload.length);
  new DataView(out.buffer).setUint32(0, payload.length + 1);
  out[4] = type.charCodeAt(0);
  out.set(payload, 5);
  return out;
}

/** hello(): the first message. on: {json, audio, file, down(willRetry)}. */
export class Link {
  constructor(hello, on) {
    this.hello = hello;
    this.on = on;
    this.retry = false; // until welcomed with a token
    this.wait = 1000;
    this.closed = false;
    this.clock = setInterval(() => this.tick(), 1000);
    this.open();
  }

  open() {
    clearTimeout(this.timer);
    this.welcomed = this.pairing = false;
    const ws = this.ws = new WebSocket(`wss://${location.host}/link`);
    ws.binaryType = "arraybuffer";
    this.got = this.sent = Date.now();
    ws.onopen = () => this.send(this.hello());
    ws.onmessage = e => this.read(ws, e.data);
    ws.onclose = () => this.lost(ws);
  }

  lost(ws) {
    if (ws !== this.ws) return;
    this.ws = null;
    ws.onmessage = ws.onclose = null;
    ws.close();
    const again = this.retry && !this.closed;
    if (again) {
      this.timer = setTimeout(() => this.open(), this.wait);
      this.wait = Math.min(15000, this.wait * 2);
    } else clearInterval(this.clock);
    if (!this.closed) this.on.down(again);
  }

  /** While the user types the code the laptop says nothing, so silence means nothing then. */
  stale() { return !this.pairing && Date.now() - this.got > IDLE; }

  tick() {
    if (!this.ws) return;
    if (this.stale()) this.lost(this.ws);
    else if (Date.now() - this.sent > PING) this.send({op: "ping"});
  }

  /** The page is looked at again, or the network is back. */
  wake() {
    if (this.closed) return;
    if (this.ws) this.tick();
    if (!this.ws && this.retry) {
      this.wait = 1000;
      this.open();
    }
  }

  read(ws, data) {
    this.got = Date.now();
    const view = new DataView(data);
    for (let at = 0; at + 5 <= data.byteLength && ws === this.ws;) {
      const size = view.getUint32(at), type = String.fromCharCode(view.getUint8(at + 4));
      if (size < 1 || at + 4 + size > data.byteLength) break;
      const payload = new Uint8Array(data, at + 5, size - 1);
      at += 4 + size;
      if (type === "J") {
        let m;
        try { m = JSON.parse(utf.decode(payload)); } catch { continue; }
        if (!m || typeof m !== "object") continue;
        if (m.ev === "welcome") { this.welcomed = true; this.pairing = false; this.wait = 1000; }
        if (m.ev === "pair") this.pairing = true;
        this.on.json(m);
      } else if (type === "A") this.on.audio(payload.slice());
      else if (type === "B" && payload.length >= 2) {
        const head = payload[0] << 8 | payload[1];
        let header;
        try { header = JSON.parse(utf.decode(payload.subarray(2, 2 + head))); } catch { continue; }
        this.on.file(header ?? {}, payload.slice(2 + head));
      }
    }
    // Timers of a hidden page are slowed down; the laptop's pings are not.
    if (ws === this.ws && Date.now() - this.sent > PING) this.send({op: "ping"});
  }

  write(data) {
    if (this.ws?.readyState !== WebSocket.OPEN) return false;
    this.sent = Date.now();
    this.ws.send(data);
    return true;
  }

  send(message) { return this.write(frame("J", text.encode(JSON.stringify(message)))); }

  sendAudio(pcm) { if (this.welcomed) this.write(frame("A", pcm)); }

  sendFile(header, bytes) {
    const head = text.encode(JSON.stringify(header)), out = new Uint8Array(2 + head.length + bytes.length);
    out[0] = head.length >> 8;
    out[1] = head.length & 255;
    out.set(head, 2);
    out.set(bytes, 2 + head.length);
    this.write(frame("B", out));
  }

  close(bye) {
    this.closed = true;
    clearTimeout(this.timer);
    clearInterval(this.clock);
    if (bye && this.welcomed) this.send({op: "bye"});
    this.ws?.close();
    this.ws = null;
  }
}
