import { useEffect, useRef } from "react";
import * as THREE from "three";
import { useFrame, useThree } from "@react-three/fiber";
import { PLACES, TABLE, headOf } from "./places.js";
import { onCue, reducedMotion, useStage } from "./store.js";

/**
 * The camera operator. Each shot is a position, a point to watch, and a lens.
 * New speakers get a cut; everything else is a slow move, as in a film.
 */
const SHOTS = {
  door: [{ from: [-1.4, 2.5, 6.8], to: [0.3, 1.75, -4], lens: 44, drift: [1.6, -0.2, -1.0] }],
  desk: [{ from: [0, 1.92, -2.42], to: [0, 0.8, -3.72], lens: 44, drift: [0.03, 0, 0] }],
  dock: [{ from: [2.35, 1.62, -2.95], to: [4.0, 1.42, -5.0], lens: 33, drift: [0.22, 0, -0.1] }],
  room: [
    { from: [0, 1.95, 4.5], to: [0, 1.4, -4], lens: 42, drift: [0, -0.06, -0.7] },
    { from: [-3.1, 2.1, 3.0], to: [0.9, 1.3, -4], lens: 44, drift: [0.8, 0, -0.2] },
  ],
  prosecution: [
    { from: [-0.55, 1.56, 1.35], to: [-1.72, 1.36, -1.1], lens: 34, drift: [-0.1, 0, -0.32] },
    { from: [-1.2, 1.6, 0.35], to: [-1.76, 1.5, -1.1], lens: 32, drift: [-0.05, 0, -0.16] },
    { from: [-2.95, 1.45, 0.75], to: [-1.55, 1.38, -1.2], lens: 36, drift: [0.22, 0, 0] },
  ],
  defense: [
    { from: [0.55, 1.58, 1.35], to: [1.72, 1.4, -1.1], lens: 34, drift: [0.1, 0, -0.32] },
    { from: [1.2, 1.64, 0.35], to: [1.76, 1.55, -1.1], lens: 32, drift: [0.05, 0, -0.16] },
    { from: [2.95, 1.47, 0.75], to: [1.55, 1.42, -1.2], lens: 36, drift: [-0.22, 0, 0] },
  ],
  judge: [
    { from: [0.35, 1.78, -4.35], to: [0, 2.12, -8.4], lens: 25, drift: [-0.1, 0.03, -0.35] },
    { from: [-1.0, 2.05, -5.0], to: [0.02, 2.14, -8.4], lens: 26, drift: [0.25, 0, -0.1] },
  ],
  defendant: [{ from: [2.7, 1.62, -2.9], to: [4.25, 1.6, -5.0], lens: 27, drift: [0.12, 0, -0.2] }],
  exhibits: [{ from: [0, 1.72, -2.3], to: [0, 0.88, -3.6], lens: 40, drift: [0, -0.05, -0.12] }],
  vote: [{ from: [0, 2.25, 4.4], to: [0, 1.75, -6], lens: 40, drift: [0, -0.2, -1.5] }],
};

const BASE_ASPECT = 1.6;
const PUSH_SECONDS = 9;

export function Director() {
  const { camera, gl, size } = useThree();
  const scene = useStage((s) => s.scene);
  const focus = useStage((s) => s.focus);
  const inspecting = useStage((s) => s.inspecting);
  const rig = useRef({
    shot: SHOTS.door[0], since: 0, key: "", take: {}, shake: 0,
    position: new THREE.Vector3(...SHOTS.door[0].from),
    target: new THREE.Vector3(...SHOTS.door[0].to),
    lens: SHOTS.door[0].lens,
    look: [0, 0], wish: [0, 0], held: false, touched: 0,
  });

  // -- choose the shot
  useEffect(() => {
    const r = rig.current;
    const name =
      scene === "trial" || scene === "verdict" ? (inspecting ? "exhibits" : focus ?? "room") : scene;
    const list = SHOTS[name] ?? SHOTS.room;
    const take = ((r.take[name] ?? -1) + 1) % list.length;
    r.take[name] = take;
    const from = r.key;
    r.key = `${scene}:${name}`;
    r.shot = list[take];
    r.since = 0;
    r.look = [0, 0];
    r.wish = [0, 0];
    // Cut between speakers; glide when moving through the building.
    // A camera that was just built (the quality changed) starts where it should be.
    const rebuilt = !from && scene !== "door";
    const cut = rebuilt || (scene === "trial" && from.startsWith("trial") && name !== "room" && !reducedMotion());
    if (cut || reducedMotion()) {
      r.position.set(...r.shot.from);
      r.target.set(...r.shot.to);
      r.lens = r.shot.lens;
    }
  }, [scene, focus, inspecting]);

  useEffect(
    () =>
      onCue((name, power = 1) => {
        if (reducedMotion()) return;
        if (name === "gavel") rig.current.shake = 0.6;
        if (name === "lightning") rig.current.shake = Math.max(rig.current.shake, power * 0.25);
      }),
    [],
  );

  // -- drag to look around, from anywhere on the canvas
  useEffect(() => {
    const el = gl.domElement;
    const r = rig.current;
    let last = null;
    const down = (e) => {
      if (e.button) return;
      last = [e.clientX, e.clientY];
      r.held = true;
    };
    const move = (e) => {
      if (!last) return;
      r.wish[0] = THREE.MathUtils.clamp(r.wish[0] + (e.clientX - last[0]) * 0.0032, -1.1, 1.1);
      r.wish[1] = THREE.MathUtils.clamp(r.wish[1] + (e.clientY - last[1]) * 0.0024, -0.3, 0.35);
      last = [e.clientX, e.clientY];
      r.touched = 0;
    };
    const up = () => {
      last = null;
      r.held = false;
      r.touched = 0;
    };
    el.addEventListener("pointerdown", down);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return () => {
      el.removeEventListener("pointerdown", down);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, [gl]);

  useFrame(({ clock }, rawDelta) => {
    const r = rig.current;
    const delta = Math.min(rawDelta, 0.1);
    r.since += delta;
    r.touched += delta;
    if (!r.held && r.touched > 3.5) r.wish = [r.wish[0] * Math.exp(-delta), r.wish[1] * Math.exp(-delta)];
    r.look[0] += (r.wish[0] - r.look[0]) * (1 - Math.exp(-delta * 9));
    r.look[1] += (r.wish[1] - r.look[1]) * (1 - Math.exp(-delta * 9));

    const push = reducedMotion() ? 0 : easeOut(Math.min(1, r.since / PUSH_SECONDS));
    const { from, to, drift, lens } = r.shot;
    const glide = 1 - Math.exp(-delta * 2.1);
    r.position.x += (from[0] + drift[0] * push - r.position.x) * glide;
    r.position.y += (from[1] + drift[1] * push - r.position.y) * glide;
    r.position.z += (from[2] + drift[2] * push - r.position.z) * glide;
    r.target.lerp(want.set(...to), glide);
    r.lens += (lens - r.lens) * glide;

    camera.position.copy(r.position);
    if (!reducedMotion()) {
      // Barely there: a held camera rather than a tripod.
      const t = clock.elapsedTime;
      camera.position.x += Math.sin(t * 0.37) * 0.008;
      camera.position.y += Math.sin(t * 0.53 + 1) * 0.006;
      r.shake *= Math.exp(-delta * 7);
      camera.position.y += Math.sin(t * 61) * 0.012 * r.shake;
    }
    camera.lookAt(r.target);
    camera.rotateOnWorldAxis(UP, r.look[0]);
    camera.rotateX(r.look[1]);

    // Tall screens keep the same people in frame by widening the lens.
    const aspect = size.width / size.height;
    const half = Math.tan(THREE.MathUtils.degToRad(r.lens / 2));
    const close = scene === "trial" && focus && focus !== "exhibits" && focus !== "vote";
    const give = close ? 0.4 : scene === "desk" || focus === "exhibits" ? 0.86 : 0.7;
    const widened = aspect < BASE_ASPECT ? half * Math.min(2.6, (BASE_ASPECT / aspect) ** give) : half;
    camera.fov = THREE.MathUtils.radToDeg(Math.atan(widened)) * 2;
    const { liftX, liftY } = framing(scene, aspect);
    camera.setViewOffset(size.width, size.height, size.width * liftX, size.height * liftY, size.width, size.height);
    camera.updateProjectionMatrix();
  });
  return null;
}

const UP = new THREE.Vector3(0, 1, 0);
const want = new THREE.Vector3();
const easeOut = (t) => 1 - (1 - t) ** 2;

/** Slides the picture so faces are not behind the panels of each screen. */
function framing(scene, aspect) {
  if (aspect < 1) {
    return { liftX: 0, liftY: { door: 0.2, desk: 0.22, dock: 0.23, trial: 0.09 }[scene] ?? 0.06 };
  }
  return {
    liftX: { door: 0.12, desk: 0.15, dock: -0.17 }[scene] ?? 0,
    liftY: { trial: 0.07, verdict: 0.05, desk: 0.02 }[scene] ?? 0,
  };
}

/** Key light on whoever speaks, a cool edge from the windows, and a low fill. */
export function PeopleLights({ rim, quality }) {
  const key = useRef(null);
  const aim = useRef(null);
  const power = useRef(0);
  const at = useRef(new THREE.Vector3(0, 1.5, -1.2));
  useFrame((_, delta) => {
    const { speaking, focus, scene, inspecting, verdict } = useStage.getState();
    const watched = focus && PLACES[focus] ? focus : speaking;
    const table = inspecting || focus === "exhibits" || scene === "desk";
    const on = scene === "dock" ? "defendant" : table ? "exhibits" : watched;
    const goal = on === "exhibits" ? TABLE : on && PLACES[on] ? headOf(on) : [0, 1.5, -1.6];
    at.current.lerp(want.set(...goal), 1 - Math.exp(-delta * 6));
    const wanted = verdict ? 24 : table ? 13 : on ? 36 : 24;
    power.current += (wanted - power.current) * (1 - Math.exp(-delta * 3));
    key.current.position.set(at.current.x * 0.55 + 1.1, 4.7, at.current.z + 3.1);
    key.current.intensity = power.current;
    aim.current.position.copy(at.current);
    key.current.target = aim.current;
  });
  const size = quality === "high" ? 2048 : 1024;
  return (
    <>
      <object3D ref={aim} />
      <spotLight
        ref={key}
        color="#ffd9ae"
        angle={0.5}
        penumbra={0.85}
        decay={1.6}
        castShadow={quality !== "low"}
        shadow-mapSize={[size, size]}
        shadow-bias={-0.0004}
        shadow-normalBias={0.025}
        shadow-camera-near={1}
        shadow-camera-far={13}
      />
      <directionalLight color={rim} intensity={1.1} position={[-7, 4.2, -5.5]} />
      {/* From the jury side, so faces read even in the wide shots. */}
      <pointLight color="#ffcf9d" intensity={13} distance={12} decay={1.5} position={[0.4, 2.7, 3.2]} />
      <pointLight color="#ffc890" intensity={5} distance={5} decay={1.6} position={[0.5, 3.1, -6.1]} />
      <hemisphereLight color="#ffdcb8" groundColor="#3a2118" intensity={0.5} />
    </>
  );
}
