/**
 * Finds when each mouth shape of a line is really said, from the sound itself.
 *
 * The text gives the order of the shapes; a tiny network hears which shape each
 * 10 ms of audio sounds like; a Viterbi alignment puts the two together. It runs
 * while audio is still arriving, so the part about to be heard is always placed.
 * Trained by tools/voice/train_lips.py, which has the same feature code.
 */
import MODEL from "./lips.json";

export const STEP = 0.01;
const { classes, bands: BANDS, around: AROUND, hidden: HIDDEN } = MODEL;
const SILENCE = 0;
const MOVE = -1.5;
const NEVER = -1e9;
const REACH = Math.max(...AROUND);

function unpack({ scale, values }) {
  const bytes = Uint8Array.from(atob(values), (c) => c.charCodeAt(0));
  return Float32Array.from(new Int16Array(bytes.buffer), (v) => v * scale);
}
const W1 = unpack(MODEL.w1);
const B1 = unpack(MODEL.b1);
const W2 = unpack(MODEL.w2);
const B2 = unpack(MODEL.b2);

/** Loudness of each band every 10 ms, computed as samples arrive. */
class Ear {
  constructor(rate) {
    this.rate = rate;
    this.size = Math.round(rate * 0.025);
    this.length = 1 << Math.ceil(Math.log2(this.size));
    this.window = Float64Array.from({ length: this.size }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * (i + 0.5)) / this.size));
    this.energy = this.window.reduce((sum, w) => sum + w * w, 0);
    this.re = new Float64Array(this.length);
    this.im = new Float64Array(this.length);
    this.bank = filterBank(rate, this.length);
    // Frames are centred on their moment, so the first one starts before the sound.
    this.samples = new Float32Array(this.size >> 1);
    this.dropped = -(this.size >> 1);
    this.count = 0;
  }

  /** Band loudness for every frame these samples complete. */
  push(samples, last) {
    const joined = new Float32Array(this.samples.length + samples.length + (last ? this.size : 0));
    joined.set(this.samples);
    joined.set(samples, this.samples.length);
    const until = last ? Math.floor(((this.dropped + this.samples.length + samples.length) / this.rate) * 100 + 1e-6) : Infinity;
    const out = [];
    let start = 0;
    while (this.count < until) {
      start = Math.round((this.count * this.rate) / 100) - (this.size >> 1) - this.dropped;
      if (start + this.size > joined.length) break;
      out.push(this.#bands(joined, start));
      this.count += 1;
    }
    const keep = Math.max(0, Math.min(joined.length, Math.round((this.count * this.rate) / 100) - (this.size >> 1) - this.dropped));
    this.samples = joined.slice(keep);
    this.dropped += keep;
    return out;
  }

  #bands(samples, start) {
    const { re, im, window, size, energy } = this;
    re.fill(0);
    im.fill(0);
    for (let i = 0; i < size; i += 1) re[i] = samples[start + i] * window[i];
    transform(re, im);
    const out = new Float32Array(BANDS);
    for (let b = 0; b < BANDS; b += 1) {
      const { from, weights } = this.bank[b];
      let sum = 0;
      for (let k = 0; k < weights.length; k += 1) {
        const bin = from + k;
        sum += weights[k] * (re[bin] * re[bin] + im[bin] * im[bin]);
      }
      out[b] = Math.log10(sum / energy + 1e-9);
    }
    return out;
  }
}

function filterBank(rate, length) {
  const mel = (f) => 1127 * Math.log(1 + f / 700);
  const low = mel(MODEL.low);
  const high = mel(MODEL.high);
  const f = Array.from({ length: BANDS + 2 }, (_, i) => 700 * (Math.exp((low + ((high - low) * i) / (BANDS + 1)) / 1127) - 1));
  return Array.from({ length: BANDS }, (_, b) => {
    const from = Math.ceil((f[b] * length) / rate);
    const to = Math.min(length / 2, Math.floor((f[b + 2] * length) / rate));
    const weights = [];
    for (let bin = from; bin <= to; bin += 1) {
      const hertz = (bin * rate) / length;
      weights.push(Math.max(0, Math.min((hertz - f[b]) / (f[b + 1] - f[b]), (f[b + 2] - hertz) / (f[b + 2] - f[b + 1]))));
    }
    const total = weights.reduce((sum, w) => sum + w, 0) || 1;
    return { from, weights: weights.map((w) => w / total) };
  });
}

/** In-place radix-2 FFT. */
function transform(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i += 1) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let size = 2; size <= n; size <<= 1) {
    const half = size >> 1;
    const stepRe = Math.cos((-2 * Math.PI) / size);
    const stepIm = Math.sin((-2 * Math.PI) / size);
    for (let at = 0; at < n; at += size) {
      let wr = 1;
      let wi = 0;
      for (let k = at; k < at + half; k += 1) {
        const m = k + half;
        const tr = re[m] * wr - im[m] * wi;
        const ti = re[m] * wi + im[m] * wr;
        re[m] = re[k] - tr;
        im[m] = im[k] - ti;
        re[k] += tr;
        im[k] += ti;
        [wr, wi] = [wr * stepRe - wi * stepIm, wr * stepIm + wi * stepRe];
      }
    }
  }
}

/** How much each frame sounds like each mouth shape, as log odds. */
function hear(frames, at, last) {
  const hidden = new Float32Array(HIDDEN);
  hidden.set(B1);
  let w = 0;
  for (const offset of AROUND) {
    const frame = frames[Math.max(0, Math.min(last, at + offset))];
    for (let b = 0; b < BANDS; b += 1) {
      const value = frame[b];
      for (let h = 0; h < HIDDEN; h += 1) hidden[h] += value * W1[w + h];
      w += HIDDEN;
    }
  }
  const out = Float32Array.from(B2);
  for (let h = 0; h < HIDDEN; h += 1) {
    if (hidden[h] <= 0) continue;
    for (let c = 0; c < out.length; c += 1) out[c] += hidden[h] * W2[h * out.length + c];
  }
  const top = Math.max(...out);
  for (let c = 0; c < out.length; c += 1) out[c] -= top;
  return out;
}

/**
 * Places the words of one line on its audio.
 * `words` is one string of shape letters per word, as the server sends them.
 */
export class Aligner {
  constructor(words, rate) {
    this.states = [{ shape: SILENCE, word: -1, stressed: false }];
    words.forEach((said, word) => {
      for (const letter of said) {
        const plain = letter.toLowerCase();
        this.states.push({ shape: classes.indexOf(plain), word, stressed: letter !== plain });
      }
      if (said) this.states.push({ shape: SILENCE, word: -1, stressed: false });
    });
    this.ear = new Ear(rate);
    this.frames = [];
    this.loudness = [];
    this.came = [];
    this.best = null;
    this.complete = false;
  }

  /** Returns true when there is something new to read from `segments()`. */
  push(samples, last = false) {
    const fresh = this.ear.push(samples, last);
    for (const frame of fresh) {
      this.frames.push(frame);
      this.loudness.push(Math.max(...frame));
    }
    this.complete ||= last;
    // A frame is judged with a little of what follows it.
    const ready = last ? this.frames.length : this.frames.length - REACH;
    const before = this.came.length;
    for (let t = before; t < ready; t += 1) this.#advance(hear(this.frames, t, this.frames.length - 1));
    return this.came.length > before || last;
  }

  #advance(scores) {
    const { states } = this;
    const n = states.length;
    const came = new Uint8Array(n);
    const next = new Float64Array(n).fill(NEVER);
    if (!this.best) {
      next[0] = scores[SILENCE];
      if (n > 1) next[1] = scores[states[1].shape];
    } else {
      const best = this.best;
      for (let s = 0; s < n; s += 1) {
        let top = best[s];
        if (s > 0 && best[s - 1] + MOVE > top) {
          top = best[s - 1] + MOVE;
          came[s] = 1;
        }
        // The pause between two words may be left out.
        if (s > 1 && states[s - 1].shape === SILENCE && best[s - 2] + MOVE > top) {
          top = best[s - 2] + MOVE;
          came[s] = 2;
        }
        next[s] = top + scores[states[s].shape];
      }
    }
    this.best = next;
    this.came.push(came);
  }

  /** `[{ shape, word, stressed, from, to }]` in seconds, for the audio so far. */
  segments() {
    const { came, best, states } = this;
    if (!best) return [];
    const n = states.length;
    let state = 0;
    if (this.complete) state = n > 1 && best[n - 2] > best[n - 1] ? n - 2 : n - 1;
    else for (let s = 1; s < n; s += 1) if (best[s] > best[state]) state = s;
    const found = [];
    let to = came.length;
    for (let t = came.length - 1; t >= 0; t -= 1) {
      const move = came[t][state];
      if (move || t === 0) {
        found.push({ ...states[state], from: t * STEP, to: to * STEP });
        to = t;
        state -= move;
      }
    }
    return found.reverse();
  }
}
