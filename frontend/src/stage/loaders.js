import * as THREE from "three";
import { useLoader } from "@react-three/fiber";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";

const withMeshopt = (loader) => loader.setMeshoptDecoder(MeshoptDecoder);
export const useModel = (url) => useLoader(GLTFLoader, url, withMeshopt);
export const preloadModel = (url) => useLoader.preload(GLTFLoader, url, withMeshopt);

const textures = new Map();
const textureLoader = new THREE.TextureLoader();

/** A shared texture. Loads in the background and never blocks a frame. */
export function texture(url, { srgb = false, repeat = true, channel = 0, flipY = true } = {}) {
  const key = `${url}:${channel}`;
  if (!textures.has(key)) {
    const map = textureLoader.load(url);
    map.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    map.wrapS = map.wrapT = repeat ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
    map.anisotropy = 8;
    map.channel = channel;
    map.flipY = flipY;
    textures.set(key, map);
  }
  return textures.get(key);
}

/**
 * A curve through the recorded poses instead of straight lines between them.
 * At 20 poses a second, straight lines show as a faint stutter in the hands.
 */
class Curve extends THREE.Interpolant {
  interpolate_(next, t0, t, t1) {
    const { resultBuffer: out, sampleValues: v, valueSize: size } = this;
    const last = v.length - size;
    const b = next * size - size;
    const c = next * size;
    const a = Math.max(0, b - size);
    const d = Math.min(last, c + size);
    const x = (t - t0) / (t1 - t0);
    const wa = ((2 - x) * x - 1) * x * 0.5;
    const wb = ((3 * x - 5) * x * x + 2) * 0.5;
    const wc = ((4 - 3 * x) * x + 1) * x * 0.5;
    const wd = (x - 1) * x * x * 0.5;
    for (let q = 0; q < size; q += 4) {
      // The same turn can be written with either sign; keep to the one next door.
      const turn = (at) => (v[at + q] * v[b + q] + v[at + q + 1] * v[b + q + 1] + v[at + q + 2] * v[b + q + 2] + v[at + q + 3] * v[b + q + 3] < 0 ? -1 : 1);
      const sa = wa * turn(a);
      const sc = wc * turn(c);
      const sd = wd * turn(d);
      let length = 0;
      for (let k = q; k < q + 4; k += 1) {
        out[k] = v[a + k] * sa + v[b + k] * wb + v[c + k] * sc + v[d + k] * sd;
        length += out[k] * out[k];
      }
      length = Math.sqrt(length) || 1;
      for (let k = q; k < q + 4; k += 1) out[k] /= length;
    }
    return out;
  }
}
const curved = function (result) {
  return new Curve(this.times, this.values, this.getValueSize(), result);
};

const CLIPS = "/stage/anims";
let clipPack = null;

/**
 * Motion capture, packed as 16-bit rotations at 20 frames a second.
 * Rotations fit every body; hip height is scaled per character by the caller.
 */
export function loadClips() {
  clipPack ??= Promise.all([
    fetch(`${CLIPS}.json`).then((r) => r.json()),
    fetch(`${CLIPS}.bin`).then((r) => r.arrayBuffer()),
    fetch("/stage/strokes.json").then((r) => r.json()),
  ]).then(([head, data, strokes]) => {
    const names = head.bones.map((name) => THREE.PropertyBinding.sanitizeNodeName(name));
    const clips = {};
    for (const [name, { frames, offset }] of Object.entries(head.clips)) {
      const times = Float32Array.from({ length: frames }, (_, i) => i / head.fps);
      const turns = new Int16Array(data, offset, frames * names.length * 4);
      const tracks = names.map((bone, b) => {
        const values = new Float32Array(frames * 4);
        for (let f = 0; f < frames; f += 1) {
          for (let k = 0; k < 4; k += 1) {
            values[f * 4 + k] = turns[(f * names.length + b) * 4 + k] / 32767;
          }
        }
        const track = new THREE.QuaternionKeyframeTrack(`${bone}.quaternion`, times, values);
        track.createInterpolant = curved;
        return track;
      });
      const at = offset + Math.ceil(turns.byteLength / 4) * 4;
      clips[name] = {
        tracks,
        times,
        duration: (frames - 1) / head.fps,
        hips: new Float32Array(data.slice(at, at + frames * 12)),
        hits: strokes[name].hits,
        hands: new Int8Array(Uint8Array.from(atob(strokes[name].hands), (c) => c.charCodeAt(0)).buffer),
      };
    }
    return clips;
  });
  return clipPack;
}

/** The clip fitted to one character. `legs` scales hip height. */
export function fitClip(name, clip, legs) {
  const hips = clip.hips.slice();
  const [x0, , z0] = hips;
  for (let i = 0; i < hips.length; i += 3) {
    // Capture drift would walk a standing speaker off their mark.
    hips[i] = (hips[i] - x0) * 0.6;
    hips[i + 1] *= legs;
    hips[i + 2] = (hips[i + 2] - z0) * 0.6;
  }
  return new THREE.AnimationClip(name, clip.duration, [
    ...clip.tracks,
    new THREE.VectorKeyframeTrack("Bip01.position", clip.times, hips, THREE.InterpolateSmooth),
  ]);
}
