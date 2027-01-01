/**
 * Plays speeches in the courtroom.
 *
 * A speech is a queue of lines. Each line's audio is requested the moment its
 * text arrives; the server streams raw audio while the voice is still being
 * generated, and it is scheduled piece by piece, so talking starts early and
 * lines join without gaps. When the server has no voice, the browser's own
 * speech is used and shaped by emotion. A character keeps whichever voice they
 * were first heard in: one line in another voice sounds like another person.
 *
 * Lips, face, hands, captions and camera all read one clock: the moment of the
 * line that is leaving the speakers right now. Nothing else starts a movement.
 */
import { Track, VISEMES } from "./track.js";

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
/** The body begins to move this long before the voice, as people do. */
const WIND_UP = 0.3;
/** Lips lead the sound slightly, and the next frame takes a moment to appear. */
const LIPS_LEAD = 0.035;
/** A line whose voice is slow to come is shown as text after this long. */
const READ_AHEAD = 0.35;
/** The next line is put on the clock this long before the current one ends. */
const HAND_OVER = 0.3;
/** A clip that fails within this many seconds is asked for again. */
const RETRY_WITHIN = 5;

/**
 * What the speaker is doing at this instant. `speech.frame()` fills it once per
 * picture, before the 3D characters read it. Mutated in place, never re-created.
 */
export const performance_ = {
  /** Who is making sound, or about to within WIND_UP. */
  role: null,
  emotion: "measured",
  intensity: 2,
  /** The line the body is playing: its track, and seconds into it (negative in the wind-up). */
  track: null,
  time: 0,
  mouth: new Float32Array(VISEMES.length),
  jaw: 0,
  beat: 0,
};

export class SpeechPlayer {
  constructor({ clipUrl, onLine, onWord, onSpeaker }) {
    this.clipUrl = clipUrl;
    this.onLine = onLine;
    this.onWord = onWord;
    this.onSpeaker = onSpeaker;
    this.queue = [];
    this.current = null;
    this.takes = []; // lines on the clock: the one being heard, then the next
    this.ticker = null;
    this.clock = { heard: 0, at: 0 };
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
    const entry = { ...line };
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
    this.#clear();
    speech?.wake?.();
    if (speech) this.onSpeaker(null);
    window.speechSynthesis?.cancel();
  }

  /** End the current speech early and go on to whatever is queued. */
  skip() {
    const speech = this.current;
    if (!speech) return;
    speech.skipped = true;
    hangUp(speech);
    this.#clear();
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
    const gone = () => this.current !== speech || speech.skipped;
    this.onSpeaker(speech.role);
    let take = null;
    for (let i = 0; !gone(); i += 1) {
      while (!speech.lines[i] && !speech.ended && !gone()) {
        await new Promise((resolve) => (speech.wake = resolve));
      }
      const line = speech.lines[i];
      if (!line || gone()) break;
      const rest = take ? (BEAT[take.line.emotion] ?? 0.12) : 0;
      take = new Take(speech, line, i, take, rest);
      this.takes.push(take);
      this.#tick();
      await this.#perform(take);
      // Move on a little early, so the next line can be placed exactly.
      await take.nearlyOver;
    }
    await take?.over;
    if (this.current !== speech) return;
    this.current = null;
    if (this.queue.length) {
      await pause(0.35);
      this.#run();
    } else {
      this.#rest();
      this.onSpeaker(null);
    }
  }

  #clear() {
    for (const take of this.takes) take.finish();
    this.takes = [];
    clearInterval(this.ticker);
    this.ticker = null;
    this.#rest();
  }

  #rest() {
    performance_.role = null;
    performance_.track = null;
    performance_.jaw = 0;
    performance_.beat = 0;
    performance_.mouth.fill(0);
  }

  // -- the clock ----------------------------------------------------------------

  /**
   * The moment of the audio timeline that is audible now. Sound leaves the
   * speakers after it was "played": a few ms on a laptop, a quarter of a second
   * on wireless headphones. The browser reports it in steps, so it is smoothed.
   */
  #heard() {
    const ctx = this.context;
    const at = now();
    const delay = ctx.outputLatency || ctx.baseLatency || 0;
    let measured = ctx.currentTime - delay;
    const stamp = ctx.getOutputTimestamp?.();
    if (stamp?.performanceTime > 0 && stamp.contextTime > 0) {
      const audible = stamp.contextTime + (at - stamp.performanceTime / 1000);
      // Some browsers report nonsense here; believe it only if it is plausible.
      if (audible <= ctx.currentTime + 0.02 && audible > ctx.currentTime - 0.6) measured = audible;
    }
    const { clock } = this;
    const expected = clock.heard + (at - clock.at);
    const off = measured - expected;
    clock.heard = Math.abs(off) > 0.1 ? measured : expected + off * 0.06;
    clock.at = at;
    return clock.heard;
  }

  /**
   * Starts lines, moves captions, ends lines. A timer rather than animation
   * frames: it keeps going in a hidden tab, so a speech never freezes half way.
   */
  #tick() {
    this.ticker ??= setInterval(() => this.#tick(), 16);
    while (this.takes.length) {
      const [take] = this.takes;
      const t = take.time();
      take.waiting ??= now();
      if (!take.shown && ((t !== null && t >= -0.05) || (t === null && now() - take.waiting > READ_AHEAD))) {
        take.shown = true;
        this.onLine({ role: take.speech.role, id: take.speech.id, index: take.index, ...take.line, audio: undefined });
      }
      if (take.shown && t !== null) {
        const count = take.track.saidAt(t + LIPS_LEAD);
        if (count !== take.count) this.onWord((take.count = count));
      }
      const length = take.length();
      if (!take.ended && (length === null || t === null || t < length)) {
        if (length !== null && t !== null && t > length - HAND_OVER) take.almost();
        return;
      }
      if (take.shown) this.onWord(take.line.text.length);
      take.finish();
      this.takes.shift();
    }
    clearInterval(this.ticker);
    this.ticker = null;
  }

  /** Called once per picture by the stage. */
  frame() {
    const p = performance_;
    let sounding = null;
    let leading = null;
    for (const take of this.takes) {
      const t = take.time();
      if (t === null) break;
      const length = take.length();
      if (t >= -WIND_UP) leading = take;
      if (t >= -0.1 && (length === null || t <= length)) sounding ??= take;
    }
    if (!leading) {
      // Between two lines the speaker holds; only the mouth rests.
      p.mouth.fill(0);
      p.jaw = 0;
      p.beat = 0;
      if (!this.takes.length && !this.current) p.role = null;
      if (p.track) p.time = Infinity;
      return;
    }
    p.role = leading.speech.role;
    p.emotion = leading.line.emotion;
    p.intensity = leading.line.intensity;
    p.track = leading.track;
    p.time = leading.time() + LIPS_LEAD;
    if (sounding) {
      const t = sounding.time() + LIPS_LEAD;
      p.jaw = sounding.track.mouthAt(t, p.mouth);
      p.beat = sounding.track.beatAt(t);
    } else {
      p.mouth.fill(0);
      p.jaw = 0;
      p.beat = 0;
    }
  }

  // -- one line -------------------------------------------------------------------

  async #perform(take) {
    const { speech, line } = take;
    const { role } = speech;
    const gone = () => this.current !== speech || speech.skipped;
    if (this.#wantsClip(role, line)) {
      const started = now();
      for (let attempt = 0; attempt < 2; attempt += 1) {
        line.audio ??= this.#fetch(line.clip);
        try {
          if (await this.#playClip(take)) {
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
    // These cannot be placed ahead of time, so they wait for the line before.
    await take.previous?.over;
    await pause(take.rest);
    if (gone()) return;
    // Once the server's voices are known to work, a line that fails is only read.
    const voice = this.heardFrom[role] ?? (line.clip && (this.serverSpoke || !this.context) ? "server" : "browser");
    if (!this.muted && window.speechSynthesis && voice === "browser") {
      if (await this.#playBrowserVoice(take)) {
        this.heardFrom[role] = "browser";
        return;
      }
    }
    if (gone()) return;
    this.#playSilently(take);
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

  #voiceOf(role) {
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
    return this.panners[role];
  }

  /** Resolves once the line is on the clock; true if there is sound. */
  async #playClip(take) {
    const { line, speech, track } = take;
    const { response, whole } = line.audio;
    const ctx = this.context;
    const bus = this.#voiceOf(speech.role);
    const sources = new Set();
    let startAt = null;
    let endAt = 0;
    take.silence = () => {
      for (const source of sources) source.stop();
    };
    const schedule = (buffer) => {
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(bus);
      // Exactly one breath after the line before, if the sound is here in time.
      const wanted = startAt === null ? take.earliest(ctx) : endAt;
      const at = Math.max(wanted, ctx.currentTime + START_CUSHION);
      const late = startAt === null ? 0 : at - endAt;
      if (late > 0.001) track.hear(new Float32Array(Math.round(late * buffer.sampleRate)), buffer.sampleRate, false);
      source.start(at);
      endAt = at + buffer.duration;
      sources.add(source);
      source.onended = () => sources.delete(source);
      if (startAt === null) {
        startAt = at;
        take.endAt = endAt;
        take.time = () => this.#heard() - startAt;
      }
      take.endAt = endAt;
    };

    const ready = await whole;
    if (take.ended) return true;
    if (ready) {
      schedule(ready);
      take.length = () => endAt - startAt;
      this.#listenAhead(take, ready);
      return true;
    }
    const res = await response;
    await new Promise((resolve, reject) => {
      readPcm(res, ctx, (buffer) => {
        if (take.ended) return;
        schedule(buffer);
        track.hear(buffer.getChannelData(0), buffer.sampleRate, false);
        resolve();
      }).then(() => {
        if (startAt !== null) {
          track.hear(new Float32Array(0), 24000, true);
          take.length = () => endAt - startAt;
        }
        resolve();
      }, (error) => {
        // Cut off half way: what arrived is still played to its end.
        if (startAt !== null) take.length = () => endAt - startAt;
        reject(error);
      });
    }).catch((error) => {
      if (startAt === null) throw error;
    });
    return startAt !== null || take.ended;
  }

  /** A finished clip is analysed in slices, well ahead of the sound, so no picture is late. */
  #listenAhead({ track }, buffer) {
    const samples = buffer.getChannelData(0);
    const size = Math.round(buffer.sampleRate * 0.6);
    let at = 0;
    const slice = () => {
      const last = at + size >= samples.length;
      track.hear(samples.subarray(at, at + size), buffer.sampleRate, last);
      at += size;
      if (!last) setTimeout(slice, 8);
    };
    slice();
  }

  // -- the browser's own voice -----------------------------------------------

  /** Resolves once it speaks (true) or has failed to (false). */
  #playBrowserVoice(take) {
    const { speech, line, track } = take;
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
      let state = "waiting";
      let begun = 0;
      let ahead = 0; // how far the guess is from the words the browser reports
      let eased = 0;
      track.guess(track.guess().length / say.rate);
      const finish = (spoke) => {
        if (state === "done") return;
        const heard = state === "speaking" || spoke;
        state = "done";
        take.finish();
        resolve(heard);
      };
      say.onstart = () => {
        state = "speaking";
        begun = now();
        take.time = () => {
          eased += (ahead - eased) * 0.08;
          return Math.min(track.length, now() - begun + eased);
        };
        resolve(true);
      };
      say.onboundary = (event) => {
        const word = track.words.find((w) => w.end > event.charIndex);
        if (word) ahead = word.from - (now() - begun);
      };
      say.onend = () => finish(true);
      say.onerror = () => {
        if (state === "waiting") {
          state = "done";
          resolve(false);
        } else finish(true);
      };
      take.silence = () => synth.cancel();
      // Some browsers accept speech and then never say it.
      setTimeout(() => {
        if (state !== "waiting") return;
        state = "done";
        synth.cancel();
        resolve(false);
      }, 2500);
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

  #playSilently(take) {
    const begun = now();
    take.track.guess(Math.max(1.2, take.line.text.length / 17));
    take.time = () => now() - begun;
    take.length = () => take.track.length;
  }
}

/** One line on the clock. `time()` is null until it is known when it starts. */
class Take {
  constructor(speech, line, index, previous, rest) {
    this.speech = speech;
    this.line = line;
    this.index = index;
    this.previous = previous;
    this.rest = rest;
    this.track = new Track(line.text, line.said);
    this.nearlyOver = new Promise((resolve) => (this.almost = resolve));
    this.over = new Promise((resolve) => (this.settle = resolve));
    this.ended = false;
  }

  time() {
    return null;
  }

  length() {
    return null;
  }

  /** When this line may start, on the audio clock. */
  earliest(ctx) {
    return this.previous?.endAt ? this.previous.endAt + this.rest : ctx.currentTime;
  }

  finish() {
    if (this.ended) return;
    this.ended = true;
    this.silence?.();
    this.previous = null;
    this.almost();
    this.settle();
  }
}

/** Cancel audio nobody will hear, so the server can move on to the next speaker. */
function hangUp(speech) {
  for (const line of speech?.lines ?? []) line.audio?.abort.abort();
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
