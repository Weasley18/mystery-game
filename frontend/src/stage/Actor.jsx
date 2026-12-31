import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { useFrame } from "@react-three/fiber";
import * as SkeletonUtils from "three/addons/utils/SkeletonUtils.js";
import { fitClip, loadClips, useModel } from "./loaders.js";
import { FACES, TALK, strengthOf } from "./faces.js";
import { WOMEN, headOf } from "./places.js";
import { stage, useStage } from "./store.js";
import { VISEMES } from "../voice/visemes.js";
import { performance_ } from "../voice/player.js";

const STANDING_HIPS = 0.905;
const tmp = { q: new THREE.Quaternion(), p: new THREE.Quaternion(), d: new THREE.Quaternion(), v: new THREE.Vector3(), f: new THREE.Vector3(), t: new THREE.Vector3() };
const FORWARD = new THREE.Vector3(0, 0, 1);
const still = new THREE.Quaternion();

/** Turns `bone` so its forward axis moves towards a world direction by `weight`. */
function aim(bone, forward, direction, weight) {
  bone.getWorldQuaternion(tmp.q);
  tmp.f.copy(forward).applyQuaternion(tmp.q);
  tmp.d.setFromUnitVectors(tmp.f, direction);
  tmp.d.slerp(still, 1 - weight);
  tmp.q.premultiply(tmp.d);
  bone.parent.getWorldQuaternion(tmp.p).invert();
  bone.quaternion.copy(tmp.p.multiply(tmp.q));
  bone.updateMatrixWorld(true);
}

function useBody(id) {
  const { scene } = useModel(`/stage/cast/${id}.glb`);
  return useMemo(() => {
    const body = SkeletonUtils.clone(scene);
    const bones = {};
    let face = null;
    body.traverse((node) => {
      if (node.name) bones[node.name] = node;
      if (!node.isMesh) return;
      node.frustumCulled = false;
      node.castShadow = true;
      node.receiveShadow = true;
      if (node.morphTargetDictionary) face ??= [];
      if (node.morphTargetDictionary) face.push(node);
      if (node.material.name.startsWith("opacity")) {
        node.material.alphaToCoverage = true;
        node.castShadow = false;
      }
      node.material.envMapIntensity = 1.5;
    });
    body.updateMatrixWorld(true);
    const forwardOf = (bone) => FORWARD.clone().applyQuaternion(bone.getWorldQuaternion(new THREE.Quaternion()).invert());
    return {
      body,
      face: face ?? [],
      root: bones.Bip01,
      head: bones.Bip01_Head,
      neck: bones.Bip01_Neck,
      eyes: [bones.Bip01_LEye, bones.Bip01_REye].filter(Boolean),
      forward: {
        head: forwardOf(bones.Bip01_Head),
        neck: forwardOf(bones.Bip01_Neck),
        eyes: [bones.Bip01_LEye, bones.Bip01_REye].filter(Boolean).map(forwardOf),
      },
      eyeRest: [bones.Bip01_LEye, bones.Bip01_REye].filter(Boolean).map((b) => b.quaternion.clone()),
      legs: bones.Bip01.position.y / STANDING_HIPS,
    };
  }, [scene]);
}

/** Plays mocap with cross-fades. `play(name)` is safe to call every frame. */
function usePerformer(person, first) {
  const [performer, setPerformer] = useState(null);
  useEffect(() => {
    let live = true;
    const mixer = new THREE.AnimationMixer(person.body);
    const actions = new Map();
    let current = null;
    loadClips().then((clips) => {
      if (!live) return;
      const play = (name, fade = 0.5) => {
        if (current?.name === name || !clips[name]) return;
        if (!actions.has(name)) actions.set(name, mixer.clipAction(fitClip(name, clips[name], person.legs)));
        const action = actions.get(name);
        action.reset().setEffectiveWeight(1).play();
        // Mid-gesture starts keep repeats from looking like repeats.
        action.time = current ? Math.random() * clips[name].duration * 0.6 : Math.random() * 2;
        if (current) action.crossFadeFrom(current.action, fade, false);
        current = { name, action };
      };
      play(first);
      setPerformer({ mixer, play });
    });
    return () => {
      live = false;
      mixer.stopAllAction();
      mixer.uncacheRoot(person.body);
    };
  }, [person, first]);
  return performer;
}

const pickOne = (list) => list[Math.floor(Math.random() * list.length)];

/** What a character does, given who is speaking. */
function direct(role, id, memory) {
  const { speaking, line, thinking } = stage.get();
  const talking = speaking === role && line;
  const woman = WOMEN.has(id);
  if (role === "judge") {
    return { clip: "sit_judge", face: talking ? line.emotion : "stern", watch: talking ? "jury" : speaking };
  }
  if (role === "defendant") {
    const accused = speaking === "prosecution" || speaking === "judge";
    return { clip: woman ? "idle_nervous" : "idle_nervous_m", face: accused ? "afraid" : "attentive", watch: speaking ?? "floor" };
  }
  if (role === "bailiff") return { clip: "idle_m", face: "neutral", watch: speaking ?? "jury" };
  if (talking) {
    const key = `${line.id}:${line.index}`;
    if (memory.line !== key) {
      memory.line = key;
      const options = TALK[line.emotion] ?? TALK.measured;
      memory.talk = options.includes(memory.talk) ? memory.talk : pickOne(options);
    }
    return { clip: memory.talk, face: line.emotion, watch: "jury" };
  }
  if (thinking === role) return { clip: "thinking", face: "attentive", watch: "jury" };
  if (speaking === "prosecution" || speaking === "defense") {
    return { clip: woman ? "listen2" : "listen", face: "doubtful", watch: speaking };
  }
  return { clip: woman ? "idle_f" : "idle_m", face: "attentive", watch: speaking ?? "jury" };
}

export function Actor({ role, id, at, turn, onPick }) {
  const person = useBody(id);
  const performer = usePerformer(person, role === "judge" ? "sit_judge" : WOMEN.has(id) ? "idle_f" : "idle_m");
  const memory = useRef({ blinkAt: 1 + Math.random() * 3, dartAt: 0, dart: [0, 0], look: null, face: {}, line: null, talk: null });
  const pickable = useStage((s) => s.pickable);
  const [hover, setHover] = useState(false);

  useEffect(() => {
    document.body.style.cursor = hover && pickable ? "pointer" : "";
    return () => (document.body.style.cursor = "");
  }, [hover, pickable]);

  useFrame(({ camera, clock }, rawDelta) => {
    if (!performer) return;
    const delta = Math.min(rawDelta, 0.1);
    const now = clock.elapsedTime;
    const m = memory.current;
    const act = direct(role, id, m);
    performer.play(act.clip);
    performer.mixer.update(delta);
    person.body.updateMatrixWorld(true);

    // -- gaze
    const eye = person.head.getWorldPosition(tmp.v);
    if (act.watch === "jury" || !act.watch) tmp.t.copy(camera.position);
    else if (act.watch === "floor") tmp.t.set(at[0] - 1.5, 0.4, at[2] + 2.5);
    else tmp.t.set(...headOf(act.watch));
    const wish = tmp.t.sub(eye).normalize();
    m.look ??= wish.clone();
    m.look.lerp(wish, 1 - Math.exp(-delta * 4)).normalize();
    // Nobody turns their head past their shoulder.
    const front = tmp.f.set(Math.sin(turn), 0, Math.cos(turn));
    const angle = m.look.angleTo(front);
    const limit = 1.15;
    const goal = m.goal ?? (m.goal = new THREE.Vector3());
    goal.copy(m.look);
    if (angle > limit) goal.lerp(front, (angle - limit) / angle).normalize();
    const follow = act.watch === "floor" ? 0.6 : 0.82;
    aim(person.neck, person.forward.neck, goal, follow * 0.35);
    aim(person.head, person.forward.head, goal, follow * 0.75);

    if (now > m.dartAt) {
      m.dartAt = now + 0.5 + Math.random() * 1.9;
      m.dart = Math.random() < 0.35 ? [(Math.random() - 0.5) * 0.24, (Math.random() - 0.5) * 0.1] : [0, 0];
    }
    const glance = m.glance ?? (m.glance = new THREE.Vector3());
    glance.copy(m.look);
    glance.x += m.dart[0];
    glance.y += m.dart[1];
    glance.normalize();
    person.eyes.forEach((bone, i) => {
      bone.quaternion.copy(person.eyeRest[i]);
      bone.updateMatrixWorld(true);
      bone.getWorldQuaternion(tmp.q);
      const ahead = tmp.f.copy(person.forward.eyes[i]).applyQuaternion(tmp.q);
      const off = ahead.angleTo(glance);
      aim(bone, person.forward.eyes[i], glance, off > 0.42 ? 0.42 / off : 1);
    });

    // -- face
    let blink = 0;
    if (now > m.blinkAt) {
      const t = (now - m.blinkAt) / 0.17;
      blink = t < 1 ? Math.sin(t * Math.PI) : 0;
      if (t >= 1) m.blinkAt = now + (Math.random() < 0.18 ? 0.14 : 1.8 + Math.random() * 3.6);
    }
    const talking = performance_.role === role;
    const strength = talking ? strengthOf(performance_.intensity) : 1;
    const wanted = FACES[act.face] ?? FACES.neutral;
    const ease = 1 - Math.exp(-delta * 7);
    for (const mesh of person.face) {
      const { morphTargetDictionary: names, morphTargetInfluences: values } = mesh;
      for (const name in names) {
        if (name.startsWith("v_")) continue;
        let goalValue = (wanted[name] ?? 0) * strength;
        // A smile or frown must not fight the lips while they form words.
        if (talking && name.startsWith("mouth")) goalValue *= 0.6;
        const value = (m.face[name] ?? 0) + (goalValue - (m.face[name] ?? 0)) * ease;
        m.face[name] = value;
        values[names[name]] = name.startsWith("eyeBlink") ? Math.max(value, blink) : Math.min(1, value);
      }
      VISEMES.forEach((name, i) => {
        const slot = names[`v_${name}`];
        if (slot === undefined) return;
        const target = talking ? performance_.mouth[i] * 0.92 : 0;
        values[slot] += (target - values[slot]) * (1 - Math.exp(-delta * 26));
      });
      if (names.jawOpen !== undefined) {
        const jaw = talking ? Math.min(0.22, performance_.level * 0.24) : 0;
        values[names.jawOpen] += (jaw - values[names.jawOpen]) * (1 - Math.exp(-delta * 20));
      }
    }
  });

  return (
    <group
      position={at}
      rotation-y={turn}
      userData={{ notInReflections: true }}
      onClick={pickable && onPick ? (event) => { event.stopPropagation(); onPick(role); } : undefined}
      onPointerOver={onPick ? () => setHover(true) : undefined}
      onPointerOut={onPick ? () => setHover(false) : undefined}
    >
      <primitive object={person.body} visible={Boolean(performer)} />
      {role !== "judge" && <GroundShadow />}
    </group>
  );
}

let blob = null;
function GroundShadow() {
  blob ??= (() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 128;
    const c = canvas.getContext("2d");
    const g = c.createRadialGradient(64, 64, 6, 64, 64, 64);
    g.addColorStop(0, "rgba(0,0,0,.78)");
    g.addColorStop(0.45, "rgba(0,0,0,.36)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    c.fillStyle = g;
    c.fillRect(0, 0, 128, 128);
    return new THREE.CanvasTexture(canvas);
  })();
  return (
    <mesh rotation-x={-Math.PI / 2} position-y={0.006} renderOrder={1}>
      <planeGeometry args={[1.15, 0.95]} />
      <meshBasicMaterial map={blob} transparent depthWrite={false} />
    </mesh>
  );
}

/** Seated public: quieter and cheaper than the principals. */
export function Spectator({ id, at, turn, pose, animate }) {
  const person = useBody(id);
  const performer = usePerformer(person, pose);
  const tick = useRef(Math.floor(Math.random() * 3));
  const posed = useRef(false);
  useFrame((_, delta) => {
    if (!performer) return;
    tick.current += 1;
    if (!animate) {
      if (!posed.current) performer.mixer.update(0.1);
      posed.current = true;
    } else if (tick.current % 3 === 0) {
      performer.mixer.update(Math.min(0.2, delta * 3));
    }
  });
  return (
    <group position={at} rotation-y={turn} userData={{ notInReflections: true }}>
      <primitive object={person.body} visible={Boolean(performer)} />
    </group>
  );
}
