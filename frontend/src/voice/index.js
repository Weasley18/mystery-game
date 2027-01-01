/** The one speech player and room tone the whole app shares, wired to the stage. */
import { API_HTTP } from "../lib/api.js";
import { WOMEN } from "../stage/places.js";
import { stage } from "../stage/store.js";
import { Ambience } from "./ambience.js";
import { SpeechPlayer, performance_ } from "./player.js";

/** Characters of the caption spoken so far. Outside React: it changes many times a second. */
const wordListeners = new Set();
let said = 0;
export const onWord = (listener) => {
  wordListeners.add(listener);
  listener(said);
  return () => wordListeners.delete(listener);
};

export const speech = new SpeechPlayer({
  clipUrl: (key) => `${API_HTTP}/voice/clips/${key}`,
  onLine: (line) => {
    said = 0;
    stage.set({ line, focus: line.focus ?? line.role });
  },
  onWord: (count) => {
    said = count;
    wordListeners.forEach((listener) => listener(count));
  },
  onSpeaker: (role) => {
    if (role) {
      stage.set((s) => ({ speaking: role, thinking: s.thinking === role ? null : s.thinking, inspecting: null }));
    } else {
      stage.set((s) => ({ speaking: null, line: null, focus: s.thinking ?? null }));
    }
  },
});
export const ambience = new Ambience(speech);
if (import.meta.env.VITE_STAGE_DEBUG) Object.assign(window, { __speech: speech, __mouth: performance_ });

const MUTE_KEY = "courtroom_muted";
export function loadMuted() {
  try {
    return localStorage.getItem(MUTE_KEY) === "1";
  } catch {
    return false;
  }
}
export function setMuted(muted) {
  speech.setMuted(muted);
  ambience.setMuted(muted);
  try {
    localStorage.setItem(MUTE_KEY, muted ? "1" : "0");
  } catch {
    /* storage can be blocked */
  }
}

/** Queue one server segment, tagged with who is saying it. */
export function addSegment(turnId, role, segment, extra) {
  const cast = stage.get().cast;
  speech.add(turnId, {
    text: segment.text,
    emotion: segment.emotion,
    intensity: segment.intensity,
    clip: segment.clip,
    said: segment.said,
    female: WOMEN.has(cast?.[role]),
    ...extra,
  });
}

/** A complete speech that is already known, such as the judge's opening or a replay. */
export function perform(role, segments, { id = crypto.randomUUID(), queue = false, ...extra } = {}) {
  speech.begin({ id, role, queue });
  for (const segment of segments) addSegment(id, role, segment, extra);
  speech.end(id);
  return id;
}
