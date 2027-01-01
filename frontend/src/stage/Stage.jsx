import { Component, Suspense, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Room, RoomReflections } from "./Room.jsx";
import { Actor, Spectator } from "./Actor.jsx";
import { CaseFiles, Exhibits, Gavel } from "./Table.jsx";
import { Director, PeopleLights } from "./Director.jsx";
import { Effects } from "./Effects.jsx";
import { GALLERY_SEATS, PLACES, headOf } from "./places.js";
import { loadClips, preloadModel } from "./loaders.js";
import { moodOf } from "./moods.js";
import { stage, useStage } from "./store.js";
import { speech } from "../voice/index.js";

const DENSITY = { low: [0.7, 1], medium: [1, 1.5], high: [1, 2] };
const POSES = ["sit_a", "sit_b", "sit_c"];

export default function Stage() {
  const quality = useStage((s) => s.quality);
  const mood = useStage((s) => s.mood);
  return (
    <Fallback>
      <Canvas
        key={quality === "low" ? "low" : "full"}
        className="stage"
        shadows={quality === "low" ? false : "percentage"}
        dpr={DENSITY[quality]}
        camera={{ position: [-1.4, 2.5, 6.8], fov: 44, near: 0.08, far: 60 }}
        gl={{ antialias: quality === "low", powerPreference: "high-performance", stencil: false }}
        onCreated={({ gl }) => {
          gl.toneMapping = THREE.ACESFilmicToneMapping;
          gl.toneMappingExposure = 1.3;
          if (import.meta.env.VITE_STAGE_DEBUG) window.__gl = gl;
        }}
        aria-hidden="true"
      >
        <color attach="background" args={[moodOf(mood).haze]} />
        <fog attach="fog" args={[moodOf(mood).haze, 11, 34]} />
        <Suspense fallback={null}>
          <Room />
          <RoomReflections />
          <Gavel />
          <CaseFiles />
          <Exhibits />
          <Ready />
        </Suspense>
        <Company quality={quality} />
        <PeopleLights rim={moodOf(mood).rim} quality={quality} />
        <Director />
        <Ears />
        <Watchdog />
        {quality !== "low" && <Effects quality={quality} />}
      </Canvas>
    </Fallback>
  );
}

/** Principals first; the public files in once they are on their feet. */
function Company({ quality }) {
  const cast = useStage((s) => s.cast);
  const [seated, setSeated] = useState(false);
  useEffect(() => {
    if (!cast) return undefined;
    const timer = setTimeout(() => setSeated(true), quality === "low" ? 6000 : 2500);
    return () => clearTimeout(timer);
  }, [cast, quality]);
  if (!cast) return null;
  const pick = (role) => stage.get().pickCounsel?.(role);
  const seats = quality === "low" ? GALLERY_SEATS.slice(0, 2) : GALLERY_SEATS;
  return (
    <>
      {["defendant", "judge", "prosecution", "defense"].map((role) => (
        <Suspense key={`${role}:${cast[role]}`} fallback={null}>
          <Actor
            role={role}
            id={cast[role]}
            {...PLACES[role]}
            onPick={role === "prosecution" || role === "defense" ? pick : undefined}
          />
        </Suspense>
      ))}
      {seated && (
        <Suspense fallback={null}>
          <Actor role="bailiff" id="bailiff" {...PLACES.bailiff} />
        </Suspense>
      )}
      {seated &&
        seats.map((seat, i) => (
          <Suspense key={seat.id} fallback={null}>
            <Spectator {...seat} pose={POSES[i % 3]} animate={quality !== "low"} />
          </Suspense>
        ))}
    </>
  );
}

function Ready() {
  useEffect(() => {
    stage.set({ ready: true });
    loadClips();
    return () => stage.set({ ready: false });
  }, []);
  return null;
}

/** Voices come from where people stand, relative to the camera. */
function Ears() {
  const { camera } = useThree();
  useEffect(() => {
    for (const role of Object.keys(PLACES)) speech.place(role, ...headOf(role));
  }, []);
  // Before anything else in the picture, so everyone acts on the same instant.
  useFrame(() => speech.frame(), -1);
  useFrame(() => speech.listenFrom(camera.position, camera.getWorldDirection(ahead)));
  return null;
}
const ahead = new THREE.Vector3();

const SMOOTH = 50; // pictures a second; below this, lips and hands look late
const SHARPNESS = [1, 0.85, 0.72, 0.6];

/**
 * Keeps movement smooth. A picture drawn late is a mouth out of step with its
 * voice, so sharpness goes first, in small steps, and only then the effects.
 */
function Watchdog() {
  const { setDpr } = useThree();
  const meter = useRef({ frames: 0, seconds: 0, slow: 0, step: 0, before: 0 });
  useFrame((_, delta) => {
    const m = meter.current;
    if (document.hidden || delta > 0.5) return;
    m.frames += 1;
    m.seconds += delta;
    if (m.seconds < 1.5) return;
    const rate = m.frames / m.seconds;
    m.frames = m.seconds = 0;
    const { quality, qualityPinned, speaking } = stage.get();
    m.slow = rate < (speaking ? SMOOTH : 30) ? m.slow + 1 : 0;
    if (m.slow < 2) return;
    m.slow = 0;
    const [least, most] = DENSITY[quality];
    const full = Math.min(most, Math.max(least, window.devicePixelRatio || 1));
    // If giving up sharpness did not help, something else is the limit, such as
    // a battery saver holding the screen to 30 pictures a second. Take it back.
    const helps = !m.step || rate > m.before * 1.06;
    if (helps && m.step < SHARPNESS.length - 1) {
      m.before = rate;
      m.step += 1;
      setDpr(full * SHARPNESS[m.step]);
      return;
    }
    if (!helps && m.step < SHARPNESS.length) {
      m.step = SHARPNESS.length;
      setDpr(full);
    }
    // This rebuilds the picture, so never in the middle of a speech.
    if (!qualityPinned && !speaking && quality !== "low" && rate < 30) {
      m.step = 0;
      stage.set({ quality: quality === "high" ? "medium" : "low" });
    }
  });
  return null;
}

/** Without WebGL the case can still be heard, read and judged. */
class Fallback extends Component {
  state = { broken: !hasWebGL() };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidMount() {
    if (this.state.broken) stage.set({ ready: true });
  }
  componentDidUpdate() {
    if (this.state.broken && !stage.get().ready) stage.set({ ready: true });
  }
  componentDidCatch(error) {
    console.error("The 3D stage stopped:", error);
  }
  render() {
    return this.state.broken ? <div className="stage stage-still" aria-hidden="true" /> : this.props.children;
  }
}

function hasWebGL() {
  try {
    return Boolean(document.createElement("canvas").getContext("webgl2"));
  } catch {
    return false;
  }
}

export function preloadCast(cast) {
  for (const id of new Set(Object.values(cast ?? {}))) preloadModel(`/stage/cast/${id}.glb`);
}
