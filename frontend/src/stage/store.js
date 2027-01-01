import { create } from "zustand";

/**
 * What the 3D stage should show. The interface writes here; the stage reads it.
 *
 * scene:   "door" (sign-in) | "desk" (case files) | "dock" (case briefing) | "trial" | "verdict"
 * focus:   who the camera watches: a role, "exhibits", or null for the room
 */
export const useStage = create((set) => ({
  scene: "door",
  mood: "storm",
  cast: null,
  focus: null,
  speaking: null,
  line: null,
  /** Counsel who has been asked something and has not begun to answer. */
  thinking: null,
  selected: null,
  pickable: false,
  exhibits: [],
  exhibitsFor: null,
  inspecting: null,
  cases: [],
  caseId: null,
  verdict: null,
  quality: initialQuality(),
  ready: false,
  set,
}));

export const stage = {
  get: useStage.getState,
  set: useStage.setState,
};

// Test builds only (VITE_STAGE_DEBUG=1): lets a script pose the stage.
if (import.meta.env.VITE_STAGE_DEBUG) window.__stage = stage;

/** Things that happen once, such as a gavel strike or lightning. */
const listeners = new Set();
export const cue = (name, detail) => listeners.forEach((listener) => listener(name, detail));
export const onCue = (listener) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

function initialQuality() {
  const forced = new URLSearchParams(window.location.search).get("quality");
  if (["low", "medium", "high"].includes(forced)) return forced;
  try {
    const saved = localStorage.getItem("courtroom_quality");
    if (["low", "medium", "high"].includes(saved)) return saved;
  } catch {
    /* storage can be blocked */
  }
  const phone = matchMedia("(pointer: coarse)").matches;
  const cores = navigator.hardwareConcurrency || 4;
  if (phone) return cores >= 8 ? "medium" : "low";
  return cores >= 8 ? "high" : "medium";
}

export const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
