// AudioWorklet: the microphone at whatever rate the device has, as 40 ms frames of 16 kHz mono s16le.

class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16000; // input samples per output sample
    this.frame = new Int16Array(640);
    this.length = 0;
    this.sum = 0;
    this.filled = 0; // how much of the next output sample the input has covered, in input samples
  }

  put(value) {
    this.frame[this.length++] = Math.max(-32768, Math.min(32767, Math.round(value * 32767)));
    if (this.length < 640) return;
    this.port.postMessage(this.frame.buffer.slice(0));
    this.length = 0;
  }

  process(inputs) {
    for (const value of inputs[0][0] ?? []) {
      // Each input sample covers 1 unit; an output sample averages `step` of them (a simple low-pass). Below 16 kHz it repeats.
      let rest = 1;
      while (this.filled + rest >= this.step) {
        const part = this.step - this.filled;
        this.put((this.sum + value * part) / this.step);
        rest -= part;
        this.sum = this.filled = 0;
      }
      this.sum += value * rest;
      this.filled += rest;
    }
    return true;
  }
}

registerProcessor("mic", Mic);
