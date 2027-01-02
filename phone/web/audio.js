// The microphone, the standby gate (as Gate.java) and the speech.

/** For standby: only sound goes to the laptop, with 0.6 s before and 1.2 s after it. */
export class Gate {
  constructor(out) {
    this.out = out;
    this.before = [];
    this.floor = 500; // how loud it is here when nobody talks
    this.open = 0;
  }

  pass(pcm) {
    const samples = new Int16Array(pcm.buffer, pcm.byteOffset, pcm.length >> 1);
    let sum = 0;
    for (const s of samples) sum += s * s;
    const loud = Math.sqrt(sum / Math.max(1, samples.length));
    // down at once, up in seconds. Where it is always loud everything passes
    this.floor = Math.min(500, loud < this.floor ? (this.floor + loud) / 2 : this.floor * 1.003 + 0.01);
    if (loud > Math.max(40, this.floor * 2) || loud > 1000) this.open = 30;
    if (!this.open) {
      this.before.push(pcm);
      if (this.before.length > 15) this.before.shift();
      return;
    }
    this.open--;
    for (const old of this.before.splice(0)) this.out(old);
    this.out(pcm);
  }
}

export class Sound {
  constructor(speakingChanged) {
    this.speakingChanged = speakingChanged;
    this.playing = new Set();
    this.next = 0;
    this.mic = null;
    this.sink = null;
  }

  get speaking() { return this.playing.size > 0; }
  get recording() { return this.mic !== null; }

  /** Browsers start sound only after the user has done something. */
  unlock() {
    this.out ??= new AudioContext();
    if (this.out.state === "suspended") this.out.resume().catch(() => {});
  }

  play(bytes) {
    const ctx = this.out;
    if (ctx?.state !== "running" || bytes.length < 2) return;
    const samples = new Int16Array(bytes.buffer, 0, bytes.length >> 1);
    const buffer = ctx.createBuffer(1, samples.length, 24000), data = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) data[i] = samples[i] / 32768;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    this.next = Math.max(this.next, ctx.currentTime + 0.03);
    source.start(this.next);
    this.next += buffer.duration;
    const was = this.speaking;
    this.playing.add(source);
    source.onended = () => {
      if (this.playing.delete(source) && !this.speaking) this.speakingChanged();
    };
    if (!was) this.speakingChanged();
  }

  hush() {
    const was = this.speaking;
    for (const source of this.playing) source.stop();
    this.playing.clear();
    this.next = 0;
    if (was) this.speakingChanged();
  }

  /** Rejects with getUserMedia's error. sink gets Uint8Array frames; failed runs if the device goes away. */
  async startMic(sink, failed) {
    this.sink = sink;
    if (this.mic) return;
    const mic = this.mic = {};
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new DOMException("", "NotSupportedError");
      mic.stream = await navigator.mediaDevices.getUserMedia(
        {audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1}});
      mic.ctx = new AudioContext();
      await mic.ctx.audioWorklet.addModule("/mic.js");
      const node = new AudioWorkletNode(mic.ctx, "mic");
      node.port.onmessage = e => { if (this.mic === mic) this.sink(new Uint8Array(e.data)); };
      mic.ctx.createMediaStreamSource(mic.stream).connect(node);
      node.connect(mic.ctx.destination); // it writes nothing, but is only run when connected
      mic.ctx.resume().catch(() => {});
      mic.stream.getAudioTracks()[0].onended = () => { if (this.mic === mic) failed(); };
    } catch (error) {
      if (this.mic === mic) this.mic = null;
      this.close(mic);
      throw error;
    }
    if (this.mic !== mic) this.close(mic); // switched off while it was starting
  }

  close(mic) {
    mic.stream?.getTracks().forEach(t => t.stop());
    mic.ctx?.close().catch(() => {});
  }

  stopMic() {
    const mic = this.mic;
    this.mic = null;
    if (mic) this.close(mic);
  }
}
