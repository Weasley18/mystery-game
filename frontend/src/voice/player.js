/**
 * Plays speeches in the courtroom.
 *
 * A speech is a queue of lines. Each line's audio is requested the moment its
 * text arrives; the server streams raw audio while the voice is still being
 * generated, and it is scheduled piece by piece, so talking starts early and
 * lines join without gaps. When the server has no voice, the browser's own
 * speech is used and shaped by emotion. A character keeps whichever voice they
 * were first heard in: one line in another voice sounds like another person.
 */
import { VISEMES, expectedSeconds, mouthScript } from "./visemes.js";

/** How the browser's own voice is bent towards each emotion. */
const BROWSER_DELIVERY = {
  measured: { rate: 1, pitch: 1 },
  confident: { rate: 1.05, pitch: 1.05 },
  indignant: { rate: 1.16, pitch: 1.18 },
  scornful: { rate: 0.95, pitch: 0.88 },
  grave: { rate: 0.84, pitch: 0.8 },
  urgent: { rate: 1.25, pitch: 1.2 },
  sympathetic: { rate: 0.92, pitch: 1.04 },
  hushed: { rate: 0.86, pitch: 0.9, volume: 0.55 },
  triumphant: { rate: 1.08, pitch: 1.22 },
  rattled: { rate: 1.14, pitch: 1.3 },
};
const BEAT = { grave: 0.34, hushed: 0.3, sympathetic: 0.24, indignant: 0.16 };
const START_CUSHION = 0.06;
/** A clip that fails within this many seconds is asked for again. */
const RETRY_WITHIN = 5;

/** Read every frame by the 3D characters. Mutated in place, never re-created. */
export const performance_ = {
  role: null,
  emotion: "measured",
  intensity: 2,
  level: 0,
  mouth: new Float32Array(VISEMES.length),
};

export class SpeechPlayer {
  constructor({ clipUrl, onLine, onWord, onSpeaker }) {
    this.clipUrl = clipUrl;
    this.onLine = onLine;
    this.onWord = onWord;
    this.onSpeaker = onSpeaker;
    this.queue = [];
    this.current = null;
    this.muted = false;
    this.context = null;
    this.panners = {};
    this.voicesByRole = {};
    this.heardFrom = {}; // role -> "server" or "browser"
    this.serverSpoke = false;
  }

  /** Must run inside a click or key press, or browsers keep audio silent. */
  unlock() {
    if (!this.context) {
      const Context = window.AudioContext || window.webkitAudioContext;
      if (!Context) return;
      this.context = new Context({ latencyHint: "interactive" });
      this.output = this.context.createGain();
      const glue = this.context.createDynamicsCompressor();
      glue.threshold.value = -16;
      glue.ratio.value = 3;
      this.output.connect(glue).connect(this.context.destination);
      this.room = this.context.createConvolver();
      this.room.buffer = hallImpulse(this.context);
      const wet = this.context.createGain();
      wet.gain.value = 0.2;
      this.room.connect(wet).connect(this.output);
    }
    this.context.resume();
    if (window.speechSynthesis) window.speechSynthesis.getVoices();
  }

  setMuted(muted) {
    this.muted = muted;
    if (this.output) this.output.gain.setTargetAtTime(muted ? 0 : 1, this.context.currentTime, 0.03);
    if (muted) window.speechSynthesis?.cancel();
  }

  /** Where a character stands, so their voice comes from there. */
  place(role, x, y, z) {
    this.places = { ...this.places, [role]: [x, y, z] };
    const panner = this.panners[role];
    if (panner) movePanner(panner, x, y, z);
  }

  listenFrom(position, forward) {
    const ear = this.context?.listener;
    if (!ear) return;
    if (ear.positionX) {
      ear.positionX.value = position.x;
      ear.positionY.value = position.y;
      ear.positionZ.value = position.z;
      ear.forwardX.value = forward.x;
      ear.forwardY.value = forward.y;
      ear.forwardZ.value = forward.z;
    } else {
      ear.setPosition(position.x, position.y, position.z);
      ear.setOrientation(forward.x, forward.y, forward.z, 0, 1, 0);
    }
  }

  begin({ id, role, queue = false }) {
    if (!queue) this.stop();
    const speech = { id, role, lines: [], ended: false, wake: null };
    this.queue.push(speech);
    this.#run();
  }

  add(id, line) {
    const speech = this.#find(id);
    if (!speech) return;
    const entry = { ...line, script: mouthScript(line.text) };
    if (this.#wantsClip(speech.role, line)) entry.audio = this.#fetch(line.clip);
    speech.lines.push(entry);
    speech.wake?.();
  }

  end(id) {
    const speech = this.#find(id);
    if (!speech) return;
    speech.ended = true;
    speech.wake?.();
  }

  /** Silence everything, including speeches still waiting their turn. */
  stop() {
    const speech = this.current;
    for (const each of [speech, ...this.queue]) hangUp(each);
    this.queue = [];
    this.current = null;
    speech?.cancel?.();
    speech?.wake?.();
    performance_.role = null;
    if (speech) this.onSpeaker(null);
    window.speechSynthesis?.cancel();
    this.#rest();
  }

  /** End the current speech early and go on to whatever is queued. */
  skip() {
    const speech = this.current;
    if (!speech) return;
    speech.skipped = true;
    hangUp(speech);
    speech.cancel?.();
    speech.wake?.();
    window.speechSynthesis?.cancel();
  }

  get busy() {
    return Boolean(this.current || this.queue.length);
  }

  #find(id) {
    return this.current?.id === id ? this.current : this.queue.find((s) => s.id === id);
  }

  async #run() {
    if (this.current) return;
    const speech = this.queue.shift();
    if (!speech) return;
    this.current = speech;
    this.onSpeaker(speech.role);
    for (let i = 0; this.current === speech && !speech.skipped; i += 1) {
      while (!speech.lines[i] && !speech.ended && this.current === speech && !speech.skipped) {
        await new Promise((resolve) => (speech.wake = resolve));
      }
      const line = speech.lines[i];
      if (!line || this.current !== speech || speech.skipped) break;
      this.onLine({ role: speech.role, id: speech.id, index: i, ...line });
      performance_.role = speech.role;
      performance_.emotion = line.emotion;
      performance_.intensity = line.intensity;
      await this.#perform(speech, line);
      this.#rest();
      if (speech.lines[i + 1] || !speech.ended) {
        await pause(BEAT[line.emotion] ?? 0.12);
      }
    }
    if (this.current !== speech) return;
    this.current = null;
    if (this.queue.length) {
      await pause(0.35);
      this.#run();
    } else {
      performance_.role = null;
      this.onSpeaker(null);
    }
  }

  #rest() {
    performance_.level = 0;
    performance_.mouth.fill(0);
  }

  async #perform(speech, line) {
    const { role } = speech;
    const gone = () => this.current !== speech || speech.skipped;
    if (this.#wantsClip(role, line)) {
      const started = now();
      for (let attempt = 0; attempt < 2; attempt += 1) {
        line.audio ??= this.#fetch(line.clip);
        try {
          if (await this.#playClip(speech, line)) {
            this.heardFrom[role] = "server";
            this.serverSpoke = true;
            return;
          }
        } catch {
          /* try once more: the line must still be heard, or at least read */
        }
        line.audio = null;
        if (gone()) return;
        if (now() - started > RETRY_WITHIN) break;
      }
    }
    // Once the server's voices are known to work, a line that fails is only read.
    const voice = this.heardFrom[role] ?? (line.clip && (this.serverSpoke || !this.context) ? "server" : "browser");
    if (!this.muted && window.speechSynthesis && voice === "browser") {
      if (await this.#playBrowserVoice(speech, line)) {
        this.heardFrom[role] = "browser";
        return;
      }
    }
    if (gone()) return;
    await this.#playSilently(speech, line);
  }

  #wantsClip(role, line) {
    return Boolean(line.clip && this.context && !this.muted && this.heardFrom[role] !== "browser");
  }

  // -- server voice --------------------------------------------------------

  #fetch(clip) {
    const abort = new AbortController();
    const response = fetch(this.clipUrl(clip), { signal: abort.signal }).then((res) => {
      if (!res.ok) throw new Error(`voice ${res.status}`);
      return res;
    });
    // Decode finished clips as soon as they land, not when their turn comes.
    const whole = response.then(async (res) =>
      res.headers.get("content-type")?.startsWith("audio/mpeg")
        ? this.context.decodeAudioData(await res.arrayBuffer())
        : null,
    );
    whole.catch(() => {});
    return { response, whole, abort };
  }

  #chain(role) {
    if (!this.panners[role]) {
      const panner = this.context.createPanner();
      panner.panningModel = "HRTF";
      panner.distanceModel = "inverse";
      panner.refDistance = 4;
      panner.rolloffFactor = 0.35;
      movePanner(panner, ...(this.places?.[role] ?? [0, 1.6, -3]));
      panner.connect(this.output);
      panner.connect(this.room);
      this.panners[role] = panner;
    }
    const meter = this.context.createAnalyser();
    meter.fftSize = 512;
    meter.connect(this.panners[role]);
    return meter;
  }

  async #playClip(speech, line) {
    const { response, whole, abort } = line.audio;
    const ctx = this.context;
    const meter = this.#chain(speech.role);
    const sources = new Set();
    const envelope = new Envelope();
    const state = { startAt: null, endAt: 0, complete: false, stopped: false };
    speech.cancel = () => {
      state.stopped = true;
      abort.abort();
      for (const source of sources) source.stop();
    };

    const schedule = (buffer) => {
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(meter);
      const at = Math.max(state.endAt, ctx.currentTime + START_CUSHION);
      state.startAt ??= at;
      envelope.append(buffer.getChannelData(0), buffer.sampleRate, at - state.startAt);
      source.start(at);
      state.endAt = at + buffer.duration;
      sources.add(source);
      source.onended = () => sources.delete(source);
    };

    const ready = await whole;
    if (state.stopped) return true;
    let pump = Promise.resolve();
    if (ready) {
      schedule(ready);
      state.complete = true;
    } else {
      const res = await response;
      pump = readPcm(res, ctx, (buffer) => !state.stopped && schedule(buffer)).finally(() => {
        state.complete = true;
      });
      pump.catch(() => {});
    }

    const guess = expectedSeconds(line.script);
    await this.#animate(speech, line, meter, () => {
      if (state.stopped) return null;
      if (state.startAt === null) return state.complete ? null : 0;
      const now = ctx.currentTime - state.startAt;
      if (state.complete && ctx.currentTime >= state.endAt) return null;
      const spoken = envelope.activeUntil(now);
      return Math.min(1, spoken / (state.complete ? envelope.active : Math.max(guess, envelope.active)));
    });
    meter.disconnect();
    speech.cancel = null;
    if (state.startAt === null && !state.stopped) {
      await pump; // surfaces the network error
      return false;
    }
    return true;
  }

  // -- the browser's own voice -----------------------------------------------

  #playBrowserVoice(speech, line) {
    const synth = window.speechSynthesis;
    const voice = this.#browserVoice(speech.role, line);
    if (!voice) return Promise.resolve(false);
    return new Promise((resolve) => {
      const say = new SpeechSynthesisUtterance(line.text);
      const shape = BROWSER_DELIVERY[line.emotion] ?? BROWSER_DELIVERY.measured;
      const push = line.intensity === 3 ? 1.35 : line.intensity === 1 ? 0.6 : 1;
      say.voice = voice.voice;
      say.lang = voice.voice.lang;
      say.rate = clamp(1 + (shape.rate - 1) * push, 0.6, 1.6);
      say.pitch = clamp(voice.pitch * (1 + (shape.pitch - 1) * push), 0.1, 2);
      say.volume = shape.volume ?? 1;
      let progress = 0;
      let state = "waiting";
      let started = 0;
      const seconds = expectedSeconds(line.script, say.rate) * 1.12;
      const finish = (spoke) => {
        if (state === "done") return;
        const heard = state === "speaking" || spoke;
        state = "done";
        resolve(heard);
      };
      say.onstart = () => {
        state = "speaking";
        started = now();
        this.#animate(speech, line, null, () => {
          if (state !== "speaking") return null;
          progress = Math.max(progress, Math.min(0.99, (now() - started) / seconds));
          return progress;
        });
      };
      say.onboundary = (event) => {
        const word = line.script.words.find((w) => w.end > event.charIndex);
        if (word) progress = Math.max(word.from, progress - 0.04);
      };
      say.onend = () => finish(true);
      say.onerror = () => finish(false);
      speech.cancel = () => {
        finish(true);
        synth.cancel();
      };
      // Some browsers accept speech and then never say it.
      setTimeout(() => state === "waiting" && (synth.cancel(), finish(false)), 2500);
      synth.speak(say);
    });
  }

  #browserVoice(role, line) {
    if (this.voicesByRole[role]) return this.voicesByRole[role];
    const voices = window.speechSynthesis.getVoices().filter((v) => /^en/i.test(v.lang));
    if (!voices.length) return null;
    const rank = (v) =>
      (/natural|neural|premium|enhanced|siri/i.test(v.name) ? 4 : 0) +
      (/google|microsoft/i.test(v.name) ? 2 : 0) + (/en[-_](US|GB)/i.test(v.lang) ? 1 : 0);
    const woman = /female|woman|samantha|victoria|zira|aria|jenny|susan|karen|moira|tessa|serena|fiona|ava|allison|sonia|libby|michelle|ana\b/i;
    const man = /\bmale|\bman\b|daniel|david|mark|alex|fred|guy|davis|tony|ryan|george|james|oliver|thomas|aaron|arthur|christopher|eric|roger/i;
    const wantsWoman = line.female ?? false;
    const taken = Object.values(this.voicesByRole).map((v) => v.voice);
    const fits = (v) => (wantsWoman ? woman.test(v.name) : man.test(v.name) && !/female/i.test(v.name));
    const pool = [...voices].sort((a, b) => rank(b) - rank(a));
    const pick =
      pool.find((v) => fits(v) && !taken.includes(v)) ?? pool.find(fits) ??
      pool.find((v) => !taken.includes(v)) ?? pool[0];
    const base = role === "judge" ? 0.72 : fits(pick) ? 1 : wantsWoman ? 1.3 : 0.8;
    return (this.voicesByRole[role] = { voice: pick, pitch: base });
  }

  resetCast() {
    this.voicesByRole = {};
    this.heardFrom = {};
    this.serverSpoke = false;
  }

  // -- no sound: lips and captions still move ----------------------------------

  async #playSilently(speech, line) {
    const seconds = Math.max(1.2, line.text.length / 17);
    const started = now();
    let cancelled = false;
    speech.cancel = () => (cancelled = true);
    await this.#animate(speech, line, null, () => {
      const t = (now() - started) / seconds;
      return cancelled || t >= 1 ? null : t;
    });
    speech.cancel = null;
  }

  // -- lips and captions ---------------------------------------------------------

  /** Calls `where()` each frame for progress 0..1, until it returns null. */
  #animate(speech, line, meter, where) {
    const samples = meter && new Float32Array(meter.fftSize);
    const { shapes, words } = line.script;
    let shapeAt = 0;
    let wordAt = -1;
    return new Promise((resolve) => {
      let settled = false;
      const step = () => {
        if (settled) return;
        const at = this.current === speech ? where() : null;
        if (at === null) {
          settled = true;
          clearInterval(timer);
          this.onWord(line.text.length);
          resolve();
          return;
        }
        let level = 0.55;
        if (meter) {
          meter.getFloatTimeDomainData(samples);
          let sum = 0;
          for (const s of samples) sum += s * s;
          level = Math.min(1, Math.sqrt(sum / samples.length) * 7);
        }
        performance_.level += (level - performance_.level) * 0.5;
        while (shapes[shapeAt + 1] && at >= shapes[shapeAt].to) shapeAt += 1;
        while (shapeAt > 0 && at < shapes[shapeAt].from) shapeAt -= 1;
        const open = Math.min(1, performance_.level * 2.2);
        const mouth = performance_.mouth;
        for (let i = 0; i < mouth.length; i += 1) mouth[i] *= 0.62;
        const shape = shapes[shapeAt];
        if (shape && at > 0) {
          const next = shapes[shapeAt + 1];
          const phase = clamp((at - shape.from) / (shape.to - shape.from || 1), 0, 1);
          mouth[shape.index] = Math.max(mouth[shape.index], open * (1 - phase * 0.5));
          if (next) mouth[next.index] = Math.max(mouth[next.index], open * phase * 0.6);
        }
        while (words[wordAt + 1] && at >= words[wordAt + 1].from) wordAt += 1;
        this.onWord(wordAt >= 0 ? words[wordAt].end : 0);
      };
      // A timer rather than animation frames: it keeps going in a hidden tab,
      // so a speech never freezes half way.
      const timer = setInterval(step, 16);
      step();
    });
  }
}

/** Cancel audio nobody will hear, so the server can move on to the next speaker. */
function hangUp(speech) {
  for (const line of speech?.lines ?? []) line.audio?.abort.abort();
}

/** Tracks how much of a clip is sound rather than silence. */
class Envelope {
  frames = [];
  active = 0;
  peak = 0.02;

  append(samples, rate, offset) {
    const size = Math.round(rate / 100);
    for (let i = 0; i < samples.length; i += size) {
      let sum = 0;
      const end = Math.min(samples.length, i + size);
      for (let j = i; j < end; j += 1) sum += samples[j] * samples[j];
      const loud = Math.sqrt(sum / (end - i || 1));
      this.peak = Math.max(this.peak, loud);
      if (loud > this.peak * 0.09) this.active += (end - i) / rate;
      this.frames.push({ at: offset + i / rate, active: this.active });
    }
  }

  activeUntil(time) {
    let low = 0;
    let high = this.frames.length - 1;
    if (high < 0 || time <= 0) return 0;
    while (low < high) {
      const mid = (low + high + 1) >> 1;
      if (this.frames[mid].at <= time) low = mid;
      else high = mid - 1;
    }
    return this.frames[low].active;
  }
}

async function readPcm(response, context, onBuffer) {
  const rate = Number(response.headers.get("x-sample-rate")) || 24000;
  const reader = response.body.getReader();
  let rest = new Uint8Array(0);
  let started = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (value) {
      const joined = new Uint8Array(rest.length + value.length);
      joined.set(rest);
      joined.set(value, rest.length);
      rest = joined;
    }
    // A small first piece starts the voice; larger ones after that avoid clicks.
    const wanted = done ? 2 : rate * 2 * (started ? 0.24 : 0.16);
    if (rest.length >= wanted) {
      const usable = rest.length - (rest.length % 2);
      const view = new DataView(rest.buffer, rest.byteOffset, usable);
      const buffer = context.createBuffer(1, usable / 2, rate);
      const channel = buffer.getChannelData(0);
      for (let i = 0; i < channel.length; i += 1) channel[i] = view.getInt16(i * 2, true) / 32768;
      rest = rest.slice(usable);
      started = true;
      onBuffer(buffer);
    }
    if (done) return;
  }
}

function hallImpulse(context) {
  const seconds = 1.5;
  const buffer = context.createBuffer(2, context.sampleRate * seconds, context.sampleRate);
  for (let c = 0; c < 2; c += 1) {
    const data = buffer.getChannelData(c);
    let low = 0;
    for (let i = 0; i < data.length; i += 1) {
      const t = i / data.length;
      // Wood and curtains: highs die first.
      low += ((Math.random() * 2 - 1) - low) * (0.65 * (1 - t) + 0.06);
      data[i] = low * (1 - t) ** 3.2;
    }
  }
  return buffer;
}

function movePanner(panner, x, y, z) {
  if (panner.positionX) {
    panner.positionX.value = x;
    panner.positionY.value = y;
    panner.positionZ.value = z;
  } else {
    panner.setPosition(x, y, z);
  }
}

const now = () => performance.now() / 1000;
const pause = (seconds) => new Promise((resolve) => setTimeout(resolve, seconds * 1000));
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
