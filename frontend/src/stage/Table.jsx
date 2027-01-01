import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { useFrame } from "@react-three/fiber";
import { buildBlock, buildExhibit, buildFolder, buildGavel } from "./props.js";
import { TABLE } from "./places.js";
import { onCue, stage, useStage } from "./store.js";

const ease = (delta, speed) => 1 - Math.exp(-delta * speed);

/** Case files on the evidence table, before a case is opened. */
export function CaseFiles() {
  const cases = useStage((s) => s.cases);
  const scene = useStage((s) => s.scene);
  if (scene !== "desk" && scene !== "door") return null;
  return cases.map((item, i) => <CaseFile key={`${item.id}:${item.unlocked}`} item={item} index={i} count={cases.length} />);
}

function CaseFile({ item, index, count }) {
  const locked = item.unlocked === false;
  const folder = useMemo(
    () => buildFolder({ title: item.title, level: item.level, setting: item.setting, locked }),
    [item, locked],
  );
  const group = useRef(null);
  const [hover, setHover] = useState(false);
  const home = useMemo(() => {
    const spread = index - (count - 1) / 2;
    return [TABLE[0] + spread * 0.37, TABLE[1] + 0.004, TABLE[2] + 0.02 + Math.abs(spread) * 0.03, -spread * 0.09];
  }, [index, count]);

  useFrame(({ clock }, delta) => {
    const chosen = stage.get().caseId === item.id && !locked;
    const g = group.current;
    const lift = chosen ? 0.1 : hover && !locked ? 0.035 : 0;
    const k = ease(delta, 7);
    g.position.x += (home[0] - g.position.x) * k;
    g.position.y += (home[1] + lift + (chosen ? Math.sin(clock.elapsedTime * 1.3) * 0.004 : 0) - g.position.y) * k;
    g.position.z += (home[2] + (chosen ? 0.06 : 0) - g.position.z) * k;
    g.rotation.x += ((chosen ? 0.36 : 0) - g.rotation.x) * k;
    g.rotation.y += ((chosen ? 0 : home[3]) - g.rotation.y) * k;
  });
  useEffect(() => {
    if (hover && !locked) document.body.style.cursor = "pointer";
    return () => (document.body.style.cursor = "");
  }, [hover, locked]);

  return (
    <group
      ref={group}
      position={[home[0], home[1], home[2]]}
      rotation-y={home[3]}
      onClick={(event) => {
        event.stopPropagation();
        if (!locked) stage.get().pickCase?.(item.id);
      }}
      onPointerOver={(event) => (event.stopPropagation(), setHover(true))}
      onPointerOut={() => setHover(false)}
    >
      <primitive object={folder} />
    </group>
  );
}

/** Exhibits land on the evidence table as they are entered. */
export function Exhibits() {
  const exhibits = useStage((s) => s.exhibits);
  const caseId = useStage((s) => s.exhibitsFor);
  const scene = useStage((s) => s.scene);
  if (scene !== "trial" && scene !== "verdict") return null;
  return exhibits.map((item, i) => (
    <Exhibit key={item.id} item={item} index={i} count={Math.max(3, exhibits.length)} caseId={caseId} />
  ));
}

function Exhibit({ item, index, count, caseId }) {
  const model = useMemo(() => buildExhibit(caseId, item.id), [caseId, item.id]);
  const { middle, reach } = useMemo(() => {
    const ball = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere());
    return { middle: ball.center, reach: THREE.MathUtils.clamp(ball.radius * 3.3, 0.42, 1.1) };
  }, [model]);
  const group = useRef(null);
  const spin = useRef({ x: 0.5, y: 0, held: null });
  const home = useMemo(() => new THREE.Vector3(TABLE[0] + 0.08 + (index - (count - 1) / 2) * 0.48, TABLE[1], TABLE[2] + 0.02), [index, count]);
  const [hover, setHover] = useState(false);

  useEffect(() => {
    if (hover) document.body.style.cursor = "pointer";
    return () => (document.body.style.cursor = "");
  }, [hover]);
  useEffect(() => {
    const move = (e) => {
      const s = spin.current;
      if (!s.held) return;
      s.y += (e.clientX - s.held[0]) * 0.011;
      s.x = THREE.MathUtils.clamp(s.x + (e.clientY - s.held[1]) * 0.009, -0.5, 1.5);
      s.held = [e.clientX, e.clientY];
    };
    const up = () => (spin.current.held = null);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
  }, []);

  const drop = useRef(0.5);
  useFrame(({ camera, clock }, delta) => {
    const g = group.current;
    const s = spin.current;
    const held = stage.get().inspecting === item.id;
    const others = stage.get().inspecting && !held;
    drop.current *= Math.exp(-delta * 5);
    if (held) {
      // Sway rather than spin, so writing stays the right way up.
      const sway = Math.sin(clock.elapsedTime * 0.7) * 0.22;
      goal.setFromEuler(turn.set(s.x, s.y + sway, 0));
      camera.getWorldDirection(look).multiplyScalar(reach).add(camera.position);
      look.sub(offset.copy(middle).applyQuaternion(goal));
    } else {
      look.copy(home);
      look.y += drop.current;
      s.x = 0.5;
      s.y = 0;
      goal.setFromEuler(turn.set(0, (index - 1) * -0.12, 0));
    }
    const k = ease(delta, held ? 6 : 8);
    g.position.lerp(look, k);
    g.quaternion.slerp(goal, k);
    const size = others ? 0.001 : held ? 1 : hover ? 1.06 : 1;
    g.scale.setScalar(g.scale.x + (size - g.scale.x) * k);
  });

  return (
    <group
      ref={group}
      position={[home.x, home.y + 0.5, home.z]}
      onPointerDown={(event) => {
        if (stage.get().inspecting !== item.id) return;
        event.stopPropagation();
        spin.current.held = [event.clientX, event.clientY];
      }}
      onClick={(event) => {
        event.stopPropagation();
        if (!stage.get().inspecting && event.delta < 6) stage.get().inspect?.(item.id);
      }}
      onPointerOver={(event) => (event.stopPropagation(), setHover(true))}
      onPointerOut={() => setHover(false)}
    >
      <primitive object={model} />
    </group>
  );
}
const look = new THREE.Vector3();
const offset = new THREE.Vector3();
const goal = new THREE.Quaternion();
const turn = new THREE.Euler();

/** The gavel rests on the bench and falls on cue. */
export function Gavel() {
  const { gavel, block } = useMemo(() => ({ gavel: buildGavel(), block: buildBlock() }), []);
  const swing = useRef({ left: 0, t: 1 });
  const pivot = useRef(null);
  useEffect(() => onCue((name, knocks = 1) => name === "gavel" && (swing.current = { left: knocks, t: 0 })), []);
  useFrame((_, delta) => {
    const s = swing.current;
    let lift = 0;
    if (s.left > 0) {
      s.t += delta / 0.34;
      // Up slowly, down fast: the strike lands with the sound.
      lift = s.t < 0.72 ? Math.sin((s.t / 0.72) * Math.PI * 0.5) : Math.max(0, 1 - ((s.t - 0.72) / 0.28) ** 2);
      if (s.t >= 1) {
        s.t = 0;
        s.left -= 1;
      }
    }
    pivot.current.rotation.z = lift * 0.85;
  });
  return (
    <group position={[0.62, 1.853, -7.34]} rotation-y={0.5}>
      <primitive object={block} />
      <group position={[0.24, 0.028, 0]} ref={pivot}>
        <group position={[-0.24, 0, 0]}>
          <primitive object={gavel} />
        </group>
      </group>
    </group>
  );
}
