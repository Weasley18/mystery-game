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
  ]).then(([head, data]) => {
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
        return new THREE.QuaternionKeyframeTrack(`${bone}.quaternion`, times, values);
      });
      const at = offset + Math.ceil(turns.byteLength / 4) * 4;
      clips[name] = {
        tracks,
        times,
        duration: (frames - 1) / head.fps,
        hips: new Float32Array(data.slice(at, at + frames * 12)),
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
    new THREE.VectorKeyframeTrack("Bip01.position", clip.times, hips),
  ]);
}
