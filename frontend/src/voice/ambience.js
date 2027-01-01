/** Room sound, made in the browser: no files, no licences, nothing to download. */

export class Ambience {
  constructor(player) {
    this.player = player;
    this.mood = null;
    this.muted = false;
  }

  get context() {
    return this.player.context;
  }

  start(mood) {
    if (!this.context || this.mood === mood) return;
    this.stop();
    this.mood = mood;
    const ctx = this.context;
    this.bed = ctx.createGain();
    this.bed.gain.value = 0;
    this.bed.gain.setTargetAtTime(this.muted ? 0 : 1, ctx.currentTime, 1.2);
    this.bed.connect(ctx.destination);
    // Air in a large wooden room.
    this.#noise({ type: "lowpass", frequency: 210, gain: 0.05 });
    if (mood === "storm") {
      this.#noise({ type: "bandpass", frequency: 1700, q: 0.4, gain: 0.022, sway: 0.4 });
      this.#noise({ type: "highpass", frequency: 5200, gain: 0.006 });
      this.#noise({ type: "bandpass", frequency: 340, q: 1.2, gain: 0.03, sway: 0.9 });
    } else if (mood === "orbit") {
      this.#hum([55, 82.5, 110.4], 0.014);
      this.#noise({ type: "bandpass", frequency: 620, q: 0.7, gain: 0.012 });
    } else if (mood === "snow") {
      this.#noise({ type: "bandpass", frequency: 480, q: 1.6, gain: 0.02, sway: 0.8 });
    }
  }

  stop() {
    if (!this.bed) return;
    const bed = this.bed;
    const nodes = this.nodes ?? [];
    bed.gain.setTargetAtTime(0, this.context.currentTime, 0.4);
    setTimeout(() => {
      nodes.forEach((node) => node.stop());
      bed.disconnect();
    }, 1800);
    this.bed = null;
    this.nodes = [];
    this.mood = null;
  }

  setMuted(muted) {
    this.muted = muted;
    this.bed?.gain.setTargetAtTime(muted ? 0 : 1, this.context.currentTime, 0.1);
  }

  /** `power` 0..1: distant roll to a crack overhead. */
  thunder(power, delay = 0.9) {
    if (!this.bed || this.muted) return;
    const ctx = this.context;
    const at = ctx.currentTime + delay;
    const source = this.#source(false);
    const tone = ctx.createBiquadFilter();
    tone.type = "lowpass";
    tone.frequency.setValueAtTime(120 + power * 700, at);
    tone.frequency.exponentialRampToValueAtTime(60, at + 2.8);
    const level = ctx.createGain();
    level.gain.setValueAtTime(0.0001, at);
    level.gain.exponentialRampToValueAtTime(0.14 + power * 0.3, at + 0.07);
    level.gain.exponentialRampToValueAtTime(0.0001, at + 3.4);
    source.connect(tone).connect(level).connect(this.bed);
    source.start(at, Math.random() * 2);
    source.stop(at + 3.6);
  }

  gavel(knocks = 1) {
    const ctx = this.context;
    if (!ctx || this.muted) return;
    for (let i = 0; i < knocks; i += 1) {
      const at = ctx.currentTime + 0.02 + i * 0.34;
      for (const [frequency, decay, gain] of [[165, 0.16, 0.5], [410, 0.07, 0.3], [1250, 0.025, 0.16]]) {
        const tone = ctx.createOscillator();
        const level = ctx.createGain();
        tone.frequency.setValueAtTime(frequency * 1.25, at);
        tone.frequency.exponentialRampToValueAtTime(frequency, at + 0.03);
        level.gain.setValueAtTime(gain, at);
        level.gain.exponentialRampToValueAtTime(0.0001, at + decay);
        tone.connect(level);
        level.connect(this.player.room);
        level.connect(this.player.output);
        tone.start(at);
        tone.stop(at + decay + 0.05);
      }
    }
  }

  /** A soft two-note cue when an exhibit is entered. */
  cue() {
    const ctx = this.context;
    if (!ctx || this.muted) return;
    [392, 587].forEach((frequency, i) => {
      const at = ctx.currentTime + 0.02 + i * 0.13;
      const tone = ctx.createOscillator();
      const level = ctx.createGain();
      tone.type = "triangle";
      tone.frequency.value = frequency;
      level.gain.setValueAtTime(0.0001, at);
      level.gain.exponentialRampToValueAtTime(0.09, at + 0.02);
      level.gain.exponentialRampToValueAtTime(0.0001, at + 0.9);
      tone.connect(level).connect(this.player.room);
      tone.start(at);
      tone.stop(at + 1);
    });
  }

  #source(loop = true) {
    const ctx = this.context;
    if (!this.noise) {
      this.noise = ctx.createBuffer(1, ctx.sampleRate * 4, ctx.sampleRate);
      const data = this.noise.getChannelData(0);
      for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
    }
    const source = ctx.createBufferSource();
    source.buffer = this.noise;
    source.loop = loop;
    return source;
  }

  #noise({ type, frequency, q = 0.7, gain, sway = 0 }) {
    const ctx = this.context;
    const source = this.#source();
    const filter = ctx.createBiquadFilter();
    filter.type = type;
    filter.frequency.value = frequency;
    filter.Q.value = q;
    const level = ctx.createGain();
    level.gain.value = gain;
    source.connect(filter).connect(level).connect(this.bed);
    source.start(0, Math.random() * 3);
    (this.nodes ??= []).push(source);
    if (sway) {
      const slow = ctx.createOscillator();
      const depth = ctx.createGain();
      slow.frequency.value = 0.07 + Math.random() * 0.06;
      depth.gain.value = gain * sway * 0.7;
      slow.connect(depth).connect(level.gain);
      slow.start();
      this.nodes.push(slow);
    }
  }

  #hum(frequencies, gain) {
    const ctx = this.context;
    for (const frequency of frequencies) {
      const tone = ctx.createOscillator();
      const level = ctx.createGain();
      tone.frequency.value = frequency;
      level.gain.value = gain;
      tone.connect(level).connect(this.bed);
      tone.start();
      (this.nodes ??= []).push(tone);
    }
  }
}
