import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { useFrame, useThree } from "@react-three/fiber";
import { useModel, texture } from "./loaders.js";
import { moodOf } from "./moods.js";
import { onCue, reducedMotion, useStage } from "./store.js";
import { Weather } from "./Weather.jsx";

const T = "/stage/tex/";
const surface = (name, extra = {}) => ({
  map: texture(`${T}${name}_c.webp`, { srgb: true }),
  normalMap: texture(`${T}${name}_n.webp`),
  roughnessMap: texture(`${T}${name}_r.webp`),
  ...extra,
});

const FINISH = {
  wood: () => surface("wood", { color: "#cfb9a8" }),
  wood2: () => surface("wood", { color: "#a99385" }),
  wood3: () => surface("wood", { color: "#ffe6d0", roughness: 0.62 }),
  floor: () => surface("floor", { color: "#e6d6c6", roughness: 0.85 }),
  carpet: () => surface("carpet"),
  plaster: () => surface("plaster", { color: "#b9ab98" }),
  curtain: () => surface("velvet", { side: THREE.DoubleSide }),
  leather: () => surface("leather", { roughness: 0.9, normalScale: new THREE.Vector2(0.3, 0.3) }),
  brass: () => ({ color: "#c79a4b", metalness: 1, roughness: 0.3 }),
  blind: () => ({ color: "#b79c78", roughness: 0.7 }),
  paper: () => ({ color: "#b5ab94", roughness: 0.95 }),
  book1: () => ({ color: "#5b1f1a", roughness: 0.6 }),
  book2: () => ({ color: "#1d3b30", roughness: 0.6 }),
  book3: () => ({ color: "#27304a", roughness: 0.6 }),
  felt: () => ({ color: "#17382a", roughness: 1 }),
  shade: () => ({ color: "#0f5a36", roughness: 0.18, side: THREE.DoubleSide }),
};

/** Shared by every baked surface, so one change relights the whole room. */
export const light = {
  lamp: { value: new THREE.Color(1, 0.6, 0.3) },
  window: { value: new THREE.Color(0.3, 0.4, 0.8) },
};

/** Two baked light layers: lamps and windows. Values were stored as a square root. */
function relight(material, lampMap, windowMap) {
  material.lightMap = lampMap;
  material.lightMapIntensity = 1;
  material.onBeforeCompile = (shader) => {
    shader.uniforms.lampColor = light.lamp;
    shader.uniforms.windowColor = light.window;
    shader.uniforms.windowMap = { value: windowMap };
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        "#include <common>\nuniform vec3 lampColor;\nuniform vec3 windowColor;\nuniform sampler2D windowMap;",
      )
      .replace(
        "#include <lights_fragment_maps>",
        THREE.ShaderChunk.lights_fragment_maps
          .replace(
            "irradiance += lightMapIrradiance;",
            `float bakedLamp = lightMapTexel.r;
             float bakedWindow = texture2D( windowMap, vLightMapUv ).r;
             float lampLight = bakedLamp * bakedLamp * 4.0;
             float windowLight = bakedWindow * bakedWindow * 4.0;
             // Direct beams are far brighter than the room: roll them off so paper never glows.
             lampLight = lampLight / ( 1.0 + lampLight * 0.45 );
             windowLight = windowLight / ( 1.0 + windowLight * 0.7 );
             irradiance += PI * ( lampLight * lampColor + windowLight * windowColor );`,
          )
          // The bake already holds all diffuse light; the environment adds only reflections.
          .replace("irradiance += getIBLIrradiance( geometryNormal );", ""),
      );
  };
  material.customProgramCacheKey = () => "courtroom-relit";
  return material;
}

export function Room() {
  const { scene } = useModel("/stage/room.glb");
  const mood = useStage((s) => s.mood);
  const globes = useRef(null);
  const flash = useRef(0);
  const dim = useRef(1);

  const { room, panes } = useMemo(() => {
    const lamp = texture("/stage/tex/light_lamp.webp", { repeat: false, channel: 1, flipY: false });
    const day = texture("/stage/tex/light_window.webp", { repeat: false, channel: 1, flipY: false });
    const made = {};
    let windowGeometry = null;
    scene.traverse((node) => {
      if (!node.isMesh) return;
      const kind = node.material.name;
      node.matrixAutoUpdate = false;
      node.updateMatrix();
      if (kind === "window") {
        windowGeometry = node;
        node.visible = false;
        return;
      }
      if (kind === "emit") {
        made.emit ??= new THREE.MeshBasicMaterial({ toneMapped: false });
        node.material = made.emit;
        return;
      }
      if (kind === "glass") {
        node.material = new THREE.MeshStandardMaterial({
          color: "#ffffff", transparent: true, opacity: 0.22, roughness: 0.05, metalness: 0,
        });
        return;
      }
      if (!FINISH[kind]) return;
      made[kind] ??= relight(
        Object.assign(new THREE.MeshStandardMaterial({ name: kind, ...FINISH[kind]() })), lamp, day,
      );
      node.material = made[kind];
      node.receiveShadow = true;
      node.castShadow = false;
    });
    globes.current = made.emit;
    return { room: scene, panes: windowGeometry };
  }, [scene]);

  useEffect(
    () =>
      onCue((name, power = 1) => {
        if (name === "lightning" && !reducedMotion()) flash.current = power;
      }),
    [],
  );

  useFrame(({ clock }, delta) => {
    const m = moodOf(mood);
    const { scene: act, verdict } = useStage.getState();
    // The room holds its breath for the verdict.
    const target = act === "verdict" || verdict ? 0.42 : act === "door" ? 0.72 : 1;
    dim.current += (target - dim.current) * Math.min(1, delta * 1.4);
    flash.current *= Math.exp(-delta * 5.5);
    const flicker = 1 + Math.sin(clock.elapsedTime * 7.3) * 0.006 + Math.sin(clock.elapsedTime * 2.1) * 0.01;
    const strike = flash.current * (0.7 + 0.3 * Math.sin(clock.elapsedTime * 70));
    light.lamp.value.setRGB(...m.lamp).multiplyScalar(m.lampPower * dim.current * flicker);
    light.window.value.setRGB(...m.window).multiplyScalar(m.windowPower * (1 + strike * 9));
    if (globes.current) {
      globes.current.color.set(m.globe).multiplyScalar(2.6 * dim.current * flicker);
    }
  });

  return (
    <>
      <primitive object={room} />
      <Weather panes={panes} />
    </>
  );
}

/** Reflections and soft light for people and props, captured from the lit room itself. */
export function RoomReflections() {
  const { gl, scene } = useThree();
  const mood = useStage((s) => s.mood);
  useEffect(() => {
    let old = null;
    let target = null;
    const capture = () => {
      const maker = new THREE.PMREMGenerator(gl);
      const hidden = [];
      scene.traverse((node) => {
        if (node.userData.notInReflections && node.visible) {
          node.visible = false;
          hidden.push(node);
        }
      });
      const before = scene.environment;
      scene.environment = null;
      target = maker.fromScene(scene, 0.02, 0.1, 40, { size: 128, position: new THREE.Vector3(0, 1.7, -0.6) });
      hidden.forEach((node) => (node.visible = true));
      scene.environment = target.texture;
      old?.dispose();
      old = target;
      maker.dispose();
      if (before && before !== target.texture) before.dispose();
    };
    // Twice: at once, and again when every texture has certainly arrived.
    const timers = [setTimeout(capture, 250), setTimeout(capture, 2600)];
    return () => {
      timers.forEach(clearTimeout);
    };
  }, [gl, scene, mood]);
  return null;
}
