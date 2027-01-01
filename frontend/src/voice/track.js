/**
 * Everything the characters need to know about one line, by time in seconds:
 * which shape the mouth has, which word is being said, and where the stresses fall.
 */
import { Aligner, STEP } from "./align.js";

export const VISEMES = ["PP", "FF", "TH", "DD", "KK", "CH", "SS", "nn", "RR", "aa", "E", "I", "O", "U"];
const LETTERS = "pftdkcsnraeiou"; // the server's letters, in the same order
const SHAPE_OF = Object.fromEntries([..."-ptfdkcsnraeiou"].map((letter, i) => [i, LETTERS.indexOf(letter)]));
const LIPS_SHUT = 0;
const FIRST_VOWEL = 8;

/** Lips glide between shapes over this long. */
const GLIDE = 0.085;
/** Rough spoken lengths, for voices whose sound the page cannot hear. */
const LENGTH = { p: 0.07, f: 0.08, t: 0.06, d: 0.055, k: 0.065, c: 0.09, s: 0.09, n: 0.065, r: 0.07, a: 0.11, e: 0.1, i: 0.09, o: 0.12, u: 0.1 };
/** Words nobody leans on. */
const LIGHT = new Set(
  ("a an the and or but nor so of to in on at by for from with as if than that this these those is are was were be been " +
    "am do does did has have had will would can could should shall may might must it its he him his she her they them " +
    "their we us our you your i me my who whom which what there here").split(" "),
);
/** Nobody gestures faster than this. */
const BETWEEN_STRESSES = 0.45;

const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export class Track {
  /** `said` is one string of shape letters per word; see app/voice/mouth.py. */
  constructor(text, said) {
    this.tokens = [...text.matchAll(/\S+/g)].map((m) => ({
      end: m.index + m[0].length,
      light: LIGHT.has(m[0].toLowerCase().replace(/[^a-z]/g, "")),
      pause: /[.!?]["'”’]?$/.test(m[0]) ? 0.34 : /[,;:—–]["'”’]?$/.test(m[0]) ? 0.18 : 0,
    }));
    this.said = said?.length === this.tokens.length ? said : text.split(/\s+/).filter(Boolean).map(roughly);
    this.segments = [];
    this.words = [];
    this.stresses = [];
    this.loudness = null;
    this.normal = 0;
    this.length = null; // seconds, once known
  }

  // -- from sound -------------------------------------------------------------

  /** Add audio as it arrives. `last` closes the line. */
  hear(samples, rate, last) {
    this.aligner ??= new Aligner(this.said, rate);
    if (!this.aligner.push(samples, last)) return;
    this.loudness = this.aligner.loudness;
    this.#place(this.aligner.segments());
  }

  // -- from text alone ----------------------------------------------------------

  /** An even reading that takes `seconds`, or as long as it naturally would. */
  guess(seconds) {
    const segments = [{ shape: 0, word: -1, from: 0, to: 0.03 }];
    let at = 0.03;
    this.said.forEach((letters, word) => {
      for (const letter of letters) {
        const plain = letter.toLowerCase();
        const length = LENGTH[plain] * (letter === plain ? 1 : 1.25);
        segments.push({ shape: 1 + "ptfdkcsnraeiou".indexOf(plain), word, stressed: letter !== plain, from: at, to: (at += length) });
      }
      const { pause } = this.tokens[word];
      if (pause) segments.push({ shape: 0, word: -1, from: at, to: (at += pause) });
    });
    const scale = seconds ? seconds / at : 1;
    for (const s of segments) {
      s.from *= scale;
      s.to *= scale;
    }
    this.length = at * scale;
    this.#place(segments);
    return this;
  }

  #place(segments) {
    this.segments = segments;
    const words = [];
    for (const s of segments) if (s.word >= 0) words[s.word] ??= { from: s.from, end: this.tokens[s.word].end };
    this.words = words.filter(Boolean);
    this.#stress();
  }

  /** The syllables that carry the sentence: stressed, loud, long, and not too close together. */
  #stress() {
    const syllables = this.segments.filter((s) => s.stressed && !this.tokens[s.word].light);
    if (!syllables.length) {
      this.stresses = [];
      return;
    }
    const loud = syllables.map((s) => this.#loudest(s.from, s.to));
    const mean = loud.reduce((sum, l) => sum + l, 0) / loud.length;
    this.normal = mean;
    const weighed = syllables.map((s, i) => ({
      // The peak of a syllable is a little way into its vowel.
      at: s.from + Math.min(0.06, (s.to - s.from) * 0.4),
      weight: clamp((loud[i] - mean) / 0.5, -1, 1) + clamp((s.to - s.from - 0.09) / 0.08, -0.6, 0.8),
    }));
    const chosen = [];
    for (const syllable of [...weighed].sort((a, b) => b.weight - a.weight)) {
      if (chosen.every((c) => Math.abs(c.at - syllable.at) >= BETWEEN_STRESSES)) chosen.push(syllable);
    }
    this.stresses = chosen
      .sort((a, b) => a.at - b.at)
      .map(({ at, weight }) => ({ at, strength: clamp(0.62 + weight * 0.3, 0.25, 1) }));
  }

  #loudest(from, to) {
    if (!this.loudness) return 0;
    let top = -9;
    const end = Math.min(this.loudness.length, Math.ceil(to / STEP));
    for (let i = Math.max(0, Math.floor(from / STEP)); i < end; i += 1) top = Math.max(top, this.loudness[i]);
    return top;
  }

  // -- read every frame -----------------------------------------------------------

  /** Fills `mouth` with the weight of each shape at time `t`. Returns how open the jaw is. */
  mouthAt(t, mouth) {
    mouth.fill(0);
    const { segments } = this;
    let shut = 0;
    for (let i = before(segments, t - GLIDE); i < segments.length; i += 1) {
      const { from, to, shape } = segments[i];
      if (from - GLIDE / 2 > t) break;
      const weight = smooth((t - from) / GLIDE + 0.5) - smooth((t - to) / GLIDE + 0.5);
      const slot = SHAPE_OF[shape];
      if (weight <= 0 || slot < 0) continue;
      // P, B and M only read as such if the lips really meet, however short they are.
      if (slot === LIPS_SHUT) shut = Math.max(shut, Math.min(1, weight * 1.7));
      else mouth[slot] += weight;
    }
    const open = this.#openness(t);
    let jaw = 0;
    for (let i = 1; i < mouth.length; i += 1) {
      mouth[i] *= (1 - shut) * (i >= FIRST_VOWEL ? 0.35 + 0.75 * open : 0.95);
      if (i === 9 || i === 12) jaw += mouth[i];
      else if (i === 10) jaw += mouth[i] * 0.5;
    }
    mouth[LIPS_SHUT] = shut;
    return jaw * (0.4 + 0.6 * open);
  }

  /** 0..1: a murmur barely opens the mouth, a shout throws it open. */
  #openness(t) {
    if (!this.loudness) return 0.75;
    const at = clamp(t / STEP, 0, this.loudness.length - 1);
    const i = Math.floor(at);
    const level = this.loudness[i] + ((this.loudness[i + 1] ?? this.loudness[i]) - this.loudness[i]) * (at - i);
    return clamp(0.72 + (level - this.normal) * 0.4, 0, 1);
  }

  /** How many characters of the caption have been said. */
  saidAt(t) {
    let end = 0;
    for (const word of this.words) {
      if (word.from > t) break;
      end = word.end;
    }
    return end;
  }

  /** 0..1, peaking on each stress: the nod and the raised brow that go with it. */
  beatAt(t) {
    let beat = 0;
    for (const { at, strength } of this.stresses) {
      const off = t - at;
      if (off < -0.16) break;
      if (off < 0.42) beat = Math.max(beat, strength * (off < 0 ? smooth(1 + off / 0.16) : smooth(1 - off / 0.42)));
    }
    return beat;
  }

  /** Is there a pause here that lasts a while? */
  restingAt(t) {
    const s = this.segments[before(this.segments, t)];
    return Boolean(s && s.shape === 0 && s.to - s.from > 0.22 && t > s.from + 0.05);
  }
}

/** Index of the last segment that starts at or before `t`. */
function before(segments, t) {
  let low = 0;
  let high = segments.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (segments[mid].from <= t) low = mid;
    else high = mid - 1;
  }
  return low;
}

/** Shapes from spelling, for a line that came without them. */
function roughly(word) {
  const near = { b: "p", p: "p", m: "p", f: "f", v: "f", t: "d", d: "d", n: "n", l: "n", r: "r", k: "k", g: "k", c: "k", q: "k", x: "k", s: "s", z: "s", j: "c", w: "u", a: "a", e: "e", i: "i", y: "i", o: "o", u: "a" };
  const said = [...word.toLowerCase()].map((letter) => near[letter] ?? "").join("").replace(/(.)\1+/g, "$1");
  return said.replace(/[aeiou]/, (vowel) => vowel.toUpperCase());
}
