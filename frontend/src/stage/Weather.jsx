import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { useFrame } from "@react-three/fiber";
import { moodOf } from "./moods.js";
import { cue, onCue, reducedMotion, useStage } from "./store.js";

/** Night outside the tall windows: a storm, open space, or falling snow. */
const vertexShader = /* glsl */ `
  varying vec3 vWorld;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vWorld = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }`;
const fragmentShader = /* glsl */ `
  varying vec3 vWorld;
  uniform float time, flash;
  uniform int kind;
  uniform vec3 low, high;
  float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + 1.0), f.x), f.y);
  }
  void main() {
    // Look through the glass, so the view shifts as the camera moves.
    vec3 ray = normalize(vWorld - cameraPosition);
    vec2 view = vec2(atan(ray.z, -ray.x), asin(ray.y));
    vec2 pane = vWorld.zy;
    vec3 color = mix(low, high, smoothstep(-0.1, 0.55, view.y + 0.08 * noise(view * 6.0)));
    if (kind == 1) {
      float cloud = noise(view * vec2(5.0, 9.0) + time * 0.04) * 0.6 + noise(view * 17.0) * 0.4;
      color += cloud * cloud * vec3(0.06, 0.08, 0.13);
      color += flash * (0.35 + cloud) * vec3(0.75, 0.85, 1.25) * 2.2;
      for (int layer = 0; layer < 2; layer++) {
        float wide = 70.0 + float(layer) * 55.0;
        float lane = floor(pane.x * wide);
        float speed = 1.6 + hash(vec2(lane, 1.0 + float(layer))) * 3.2;
        vec2 drop = vec2(pane.x * wide, pane.y * 2.6 + time * speed + hash(vec2(lane, 7.0)) * 9.0);
        float side = 1.0 - abs(fract(drop.x) - 0.5) * 2.0;
        float bead = step(0.9, hash(floor(drop))) * smoothstep(0.0, 0.9, fract(drop.y)) * smoothstep(1.0, 0.92, fract(drop.y));
        color += bead * side * vec3(0.16, 0.2, 0.3) * (1.0 + flash * 7.0);
      }
    } else if (kind == 2) {
      vec2 cell = view * 90.0;
      float star = hash(floor(cell));
      float point = smoothstep(0.32, 0.0, length(fract(cell) - 0.5));
      color += step(0.985, star) * point * (0.6 + 0.4 * sin(time * 1.5 + star * 900.0)) * 2.4;
      vec2 at = view - vec2(0.12, 0.05);
      float planet = smoothstep(0.302, 0.298, length(at));
      float lit = clamp(dot(normalize(vec3(at, sqrt(max(0.0, 0.09 - dot(at, at))))), normalize(vec3(0.7, 0.5, 0.45))), 0.0, 1.0);
      float band = noise(vec2(at.x * 4.0 + time * 0.01, at.y * 34.0));
      color = mix(color, (vec3(0.10, 0.30, 0.55) + band * vec3(0.25, 0.32, 0.36)) * (lit * 1.5 + 0.015), planet);
      color += smoothstep(0.36, 0.30, length(at)) * (1.0 - planet) * vec3(0.12, 0.34, 0.62) * 0.8;
    } else {
      for (int layer = 0; layer < 3; layer++) {
        float size = 7.0 + float(layer) * 7.0;
        vec2 p = pane * size + vec2(sin(time * 0.5 + float(layer)) * 0.7, time * (2.2 - float(layer) * 0.4));
        float seed = hash(floor(p) + float(layer) * 19.0);
        vec2 off = fract(p) - 0.5 - (vec2(seed, fract(seed * 17.0)) - 0.5) * 0.6;
        color += step(0.72, seed) * smoothstep(0.16, 0.02, length(off)) * vec3(0.5, 0.56, 0.7) * (0.9 - float(layer) * 0.22);
      }
    }
    gl_FragColor = vec4(color, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }`;

export function Weather({ panes }) {
  const mood = useStage((s) => s.mood);
  const quality = useStage((s) => s.quality);
  const flash = useRef(0);
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader,
        fragmentShader,
        uniforms: {
          time: { value: 0 }, flash: { value: 0 }, kind: { value: 1 },
          low: { value: new THREE.Color() }, high: { value: new THREE.Color() },
        },
      }),
    [],
  );

  useEffect(() => {
    const m = moodOf(mood);
    material.uniforms.kind.value = m.weather;
    material.uniforms.low.value.set(m.sky[1]);
    material.uniforms.high.value.set(m.sky[0]);
  }, [mood, material]);

  useEffect(() => onCue((name, power = 1) => name === "lightning" && (flash.current = power)), []);

  // Now and then the storm speaks up.
  useEffect(() => {
    if (mood !== "storm" || reducedMotion()) return undefined;
    let timer;
    const next = () => {
      timer = setTimeout(() => {
        cue("lightning", 0.35 + Math.random() * 0.4);
        next();
      }, 14000 + Math.random() * 22000);
    };
    next();
    return () => clearTimeout(timer);
  }, [mood]);

  useFrame((_, delta) => {
    flash.current *= Math.exp(-delta * 5);
    material.uniforms.time.value += delta;
    material.uniforms.flash.value = flash.current;
  });

  return (
    <>
      {panes && <mesh geometry={panes.geometry} material={material} matrix={panes.matrixWorld} matrixAutoUpdate={false} />}
      <Shafts />
      {quality !== "low" && <Dust />}
    </>
  );
}

const WINDOWS = [4, 0, -4];

/** Light falling through each window, as soft additive sheets. */
function Shafts() {
  const mood = useStage((s) => s.mood);
  const flash = useRef(0);
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending,
        uniforms: { color: { value: new THREE.Color() }, time: { value: 0 } },
        vertexShader: `varying vec2 vUv; varying vec3 vP; void main(){ vUv = uv; vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
        fragmentShader: `varying vec2 vUv; varying vec3 vP; uniform vec3 color; uniform float time;
          void main(){
            float along = smoothstep(0.0, 0.12, vUv.x) * pow(1.0 - vUv.x, 1.5);
            float edge = smoothstep(0.0, 0.3, vUv.y) * smoothstep(1.0, 0.7, vUv.y);
            float drift = 0.8 + 0.2 * sin(vUv.y * 21.0 + time * 0.2 + vUv.x * 3.0);
            gl_FragColor = vec4(color * along * edge * drift, 1.0);
          }`,
      }),
    [],
  );
  const geometry = useMemo(() => {
    const parts = [];
    for (const z of WINDOWS) {
      for (let i = 0; i < 5; i += 1) {
        const dz = z - 0.8 + i * 0.4;
        const from = [-7.75, 4.6, dz];
        const to = [-1.2, 0.1, dz + 1.9];
        parts.push([from, [-7.75, 1.5, dz], to, [-3.9, -1.3, dz + 1.9]]);
      }
    }
    const position = [];
    const uv = [];
    const index = [];
    parts.forEach(([a, b, c, d], i) => {
      position.push(...a, ...b, ...c, ...d);
      uv.push(0, 0, 0, 1, 1, 0, 1, 1);
      const k = i * 4;
      index.push(k, k + 1, k + 2, k + 2, k + 1, k + 3);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(position, 3));
    g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
    g.setIndex(index);
    return g;
  }, []);
  useEffect(() => onCue((name, power = 1) => name === "lightning" && (flash.current = power)), []);
  useFrame((_, delta) => {
    flash.current *= Math.exp(-delta * 5);
    const m = moodOf(mood);
    material.uniforms.time.value += delta;
    material.uniforms.color.value.setRGB(...m.window).multiplyScalar(0.016 * m.windowPower * (1 + flash.current * 7));
  });
  return <mesh geometry={geometry} material={material} userData={{ notInReflections: true }} renderOrder={5} />;
}

/** Motes drifting in the light. */
function Dust({ count = 260 }) {
  const mood = useStage((s) => s.mood);
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
        uniforms: { time: { value: 0 }, color: { value: new THREE.Color() } },
        vertexShader: `attribute float seed; uniform float time; varying float vGlow;
          void main(){
            vec3 p = position;
            p.y += mod(seed * 7.0 + time * (0.02 + 0.03 * fract(seed * 13.0)), 4.4) - 2.2;
            p.x += sin(time * 0.13 + seed * 40.0) * 0.35; p.z += cos(time * 0.11 + seed * 23.0) * 0.35;
            vec4 view = modelViewMatrix * vec4(p, 1.0);
            // Bright only inside the shafts on the window side.
            vGlow = smoothstep(0.5, -5.0, p.x) * (0.4 + 0.6 * sin(time * 0.7 + seed * 90.0));
            gl_PointSize = (1.2 + 1.8 * fract(seed * 31.0)) * (5.0 / -view.z);
            gl_Position = projectionMatrix * view;
          }`,
        fragmentShader: `uniform vec3 color; varying float vGlow;
          void main(){ float d = length(gl_PointCoord - 0.5); gl_FragColor = vec4(color * vGlow * smoothstep(0.5, 0.1, d), 1.0); }`,
      }),
    [],
  );
  const geometry = useMemo(() => {
    const g = new THREE.BufferGeometry();
    const position = new Float32Array(count * 3);
    const seed = new Float32Array(count);
    for (let i = 0; i < count; i += 1) {
      position.set([-7 + Math.random() * 11, 2.2, -8 + Math.random() * 12], i * 3);
      seed[i] = Math.random();
    }
    g.setAttribute("position", new THREE.BufferAttribute(position, 3));
    g.setAttribute("seed", new THREE.BufferAttribute(seed, 1));
    return g;
  }, [count]);
  useFrame((_, delta) => {
    const m = moodOf(mood);
    material.uniforms.time.value += delta;
    material.uniforms.color.value.setRGB(...m.window).lerp(new THREE.Color(1, 0.8, 0.55), 0.35).multiplyScalar(0.2);
  });
  return <points geometry={geometry} material={material} frustumCulled={false} userData={{ notInReflections: true }} />;
}
