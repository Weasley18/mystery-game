/**
 * Plays motion capture on a character and fits it to what is being said.
 *
 * A speaker's gesture lands on the word they stress. The recordings know when
 * each of their gestures lands (strokes.json) and the voice knows when each
 * stress comes (voice/track.js), so a clip is entered at the right place and
 * played slightly faster or slower to make the two meet. Clips are also entered
 * where the hands already are, so nothing jumps when the emotion changes.
 */
import * as THREE from "three";
import { fitClip } from "./loaders.js";

const SLOWEST = 0.36;
const FASTEST = 1.8;
/** In a pause the gesture hangs in the air rather than carrying on. */
const HOLD = 0.22;
/** Before the end of a clip, slip back to an earlier part of it. */
const RUN_OUT = 0.9;

export class Body {
  constructor(root, legs, clips) {
    this.mixer = new THREE.AnimationMixer(root);
    this.root = root;
    this.legs = legs;
    this.clips = clips;
    this.actions = new Map();
    this.layers = []; // oldest first; each covers the ones before it as it fades in
    this.meeting = null;
  }

  get top() {
    return this.layers.at(-1);
  }

  /** Two of each clip, so it can fade into another part of itself. */
  #action(name) {
    for (const copy of ["a", "b", "c"]) {
      const key = `${name}:${copy}`;
      if (!this.actions.has(key)) {
        const action = this.mixer.clipAction(fitClip(key, this.clips[name], this.legs));
        action.timeScale = 0;
        this.actions.set(key, action);
      }
      const action = this.actions.get(key);
      if (!this.layers.some((layer) => layer.action === action)) return action;
    }
    return null;
  }

  #enter(name, time, fade) {
    const action = this.#action(name);
    if (!action) return;
    action.reset().play();
    this.layers.push({ name, action, time, rate: 1, age: 0, fade: this.layers.length ? fade : 0 });
    this.meeting = null;
  }

  /** Something that is not tied to a voice: standing, listening, thinking. */
  rest(name, fade = 0.7) {
    if (this.top?.name === name || !this.clips[name]) return;
    const { duration } = this.clips[name];
    const time = this.top ? this.#closest(name, 0, duration - 2) : Math.random() * 2;
    this.#enter(name, time, fade);
  }

  /** Talking. `track` and `time` come from the voice; see performance_. */
  talk(names, track, time) {
    const { top } = this;
    if (!names.includes(top?.name)) {
      const [name, at] = this.#entrance(names, track, time);
      this.#enter(name, at, 0.5);
    }
    this.#meet(track, time);
  }

  /** The clip and moment that suit both the next stresses and the hands as they are. */
  #entrance(names, track, time) {
    let best = [names[0], 0];
    let least = Infinity;
    const stresses = track.stresses.filter((s) => s.at - time > 0.2).slice(0, 3);
    for (const name of names) {
      const { hits, duration } = this.clips[name];
      const limit = duration - RUN_OUT - 1.5;
      const starts = stresses.length
        ? stresses.flatMap(({ at, strength }) =>
            hits.map(([hit, power]) => [hit - (at - time), (at - time) * 0.3 - strength * 0.2 - power * 0.2]))
        : hits.map(([hit]) => [hit - 0.5, 0]);
      for (const [start, price] of starts) {
        if (start < 0 || start > limit) continue;
        // A little chance, so the same words are not always played the same way.
        const cost = price + this.#apart(name, start + 0.2) * 4 + Math.random() * 0.12;
        if (cost < least) {
          least = cost;
          best = [name, start];
        }
      }
    }
    return best;
  }

  /** Choose which stress the next stroke lands on, and the pace that gets it there. */
  #meet(track, time) {
    const { top } = this;
    if (!Number.isFinite(time) || (track.length !== null && time > track.length)) {
      this.meeting = null;
      top.wish = HOLD;
      return;
    }
    const { hits } = this.clips[top.name];
    const { meeting } = this;
    if (meeting && (meeting.track !== track || time >= meeting.at || top.time >= meeting.hit)) this.meeting = null;
    if (!this.meeting) {
      // Every stroke should land on some stress, so the next one is not let go lightly.
      const coming = hits.filter(([hit]) => hit - top.time > 0.06).slice(0, 3);
      const stresses = track.stresses.filter(({ at }) => at - time > 0.06 && at - time < 2.6);
      let least = Infinity;
      let missed = 0;
      for (const [hit, power] of coming) {
        stresses.forEach(({ at, strength }, skipped) => {
          const pace = (hit - top.time) / (at - time);
          if (pace > FASTEST || pace < SLOWEST) return;
          const cost = Math.abs(Math.log(pace)) + missed + skipped * 0.12 - strength * power * 0.5;
          if (cost < least) {
            least = cost;
            this.meeting = { track, at, hit };
          }
        });
        missed += 0.6 + power;
      }
    }
    if (this.meeting) {
      const left = Math.max(0.02, this.meeting.at - time);
      top.wish = clamp((this.meeting.hit - top.time) / left, SLOWEST * 0.7, FASTEST * 1.5);
    } else {
      top.wish = track.restingAt(time) ? HOLD : 0.5;
    }
  }

  /** How far the hands would travel, in metres, to be as they are at `time` of clip `name`. */
  #apart(name, time) {
    const now = this.top && this.clips[this.top.name].hands;
    const then = this.clips[name].hands;
    if (!now || !then) return 0;
    const a = frameAt(now, this.top.time);
    const b = frameAt(then, time);
    let sum = 0;
    for (let k = 0; k < 6; k += 1) sum += (now[a + k] - then[b + k]) ** 2;
    return Math.sqrt(sum) / 100;
  }

  #closest(name, from, to) {
    let best = from;
    let least = Infinity;
    for (let t = from; t < to; t += 0.25) {
      const apart = this.#apart(name, t) + Math.random() * 0.03;
      if (apart < least) {
        least = apart;
        best = t;
      }
    }
    return best;
  }

  update(delta) {
    const { top } = this;
    if (!top) return;
    const { duration } = this.clips[top.name];
    if (top.time > duration - RUN_OUT && top.age > 1) {
      this.#enter(top.name, this.#closest(top.name, 0, duration * 0.6), 0.6);
    }
    for (const layer of this.layers) {
      layer.age += delta;
      const wish = layer === this.top ? (layer.wish ?? 1) : layer.rate;
      // Pace changes are eased, except that a planned landing has to be met.
      layer.rate += (wish - layer.rate) * (1 - Math.exp(-delta * 24));
      const last = this.clips[layer.name].duration - 0.01;
      layer.time = Math.min(last, layer.time + layer.rate * delta);
      layer.action.time = layer.time;
    }
    // Weights always add up to one: anything less shows the bare rest pose.
    let left = 1;
    for (let i = this.layers.length - 1; i >= 0; i -= 1) {
      const layer = this.layers[i];
      const share = layer.fade ? ease(layer.age / layer.fade) : 1;
      layer.action.setEffectiveWeight(left * (i === 0 ? 1 : share));
      left *= 1 - share;
      if (share >= 1 && i > 0) {
        for (const old of this.layers.splice(0, i)) old.action.stop();
        break;
      }
    }
    this.mixer.update(0);
  }

  dispose() {
    this.mixer.stopAllAction();
    this.mixer.uncacheRoot(this.root);
  }
}

const RATE = 20; // frames a second in the recordings
const frameAt = (hands, time) => Math.max(0, Math.min(hands.length / 6 - 1, Math.round(time * RATE))) * 6;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const ease = (x) => (x >= 1 ? 1 : x * x * (3 - 2 * x));
