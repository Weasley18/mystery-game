/**
 * Asking a question out loud.
 *
 * `record()` captures one utterance and stops by itself when the juror does.
 * `dictate()` is the fallback for servers without a listening model: the
 * browser transcribes, and no tone is reported.
 */

const RATE = 16000;
const MAX_SECONDS = 20;
const SILENCE_AFTER_SPEECH = 1.25;
const GIVE_UP = 6;

export const canRecord = () => Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
export const canDictate = () => Boolean(Recognition);

/** Resolves to a 16 kHz WAV blob, or null if nothing was said. */
export async function record({ onLevel, signal }) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const Context = window.AudioContext || window.webkitAudioContext;
  const context = new Context();
  try {
    if (signal.cancelled) return null;
    const meter = context.createAnalyser();
    meter.fftSize = 1024;
    context.createMediaStreamSource(stream).connect(meter);
    const recorder = new MediaRecorder(stream);
    const pieces = [];
    recorder.ondataavailable = (event) => event.data.size && pieces.push(event.data);
    const finished = new Promise((resolve) => (recorder.onstop = resolve));
    recorder.start();

    const spoke = await untilQuiet(meter, onLevel, signal);
    recorder.stop();
    await finished;
    if (!spoke || signal.cancelled) return null;
    const blob = new Blob(pieces, { type: recorder.mimeType });
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    return toWav(await resample(decoded));
  } finally {
    stream.getTracks().forEach((track) => track.stop());
    context.close();
    onLevel(0);
  }
}

function untilQuiet(meter, onLevel, signal) {
  const samples = new Float32Array(meter.fftSize);
  const started = performance.now();
  let floor = 0.01;
  let heardAt = 0;
  let voiced = 0; // seconds of speech so far
  let last = 0;
  return new Promise((resolve) => {
    const timer = setInterval(() => {
      meter.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const s of samples) sum += s * s;
      const loud = Math.sqrt(sum / samples.length);
      onLevel(Math.min(1, loud * 6));
      const t = (performance.now() - started) / 1000;
      const step = Math.min(0.3, t - last);
      last = t;
      if (t < 0.25) floor = Math.max(0.004, Math.min(floor, loud));
      // The room's own noise drifts, so the threshold follows it slowly.
      if (loud < floor * 2) floor += (loud - floor) * 0.03;
      if (loud > Math.max(0.012, floor * 2.6)) {
        voiced += step;
        heardAt = t;
      }
      const spoke = voiced > 0.24;
      const quiet = spoke && t - heardAt > SILENCE_AFTER_SPEECH;
      if (signal.stopped || signal.cancelled || quiet || t > MAX_SECONDS || (!spoke && t > GIVE_UP)) {
        clearInterval(timer);
        resolve(spoke || (signal.stopped && voiced > 0));
      }
    }, 40);
  });
}

async function resample(buffer) {
  const frames = Math.max(1, Math.ceil(buffer.duration * RATE));
  const offline = new OfflineAudioContext(1, frames, RATE);
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  return (await offline.startRendering()).getChannelData(0);
}

function toWav(samples) {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, value) => [...value].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true);
  view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
  return new Blob([view], { type: "audio/wav" });
}

/** Resolves to the transcript, or "" if nothing was said. */
export function dictate({ onPartial, signal }) {
  return new Promise((resolve, reject) => {
    const listener = new Recognition();
    listener.lang = "en-US";
    listener.interimResults = true;
    listener.continuous = false;
    let heard = "";
    const watch = setInterval(() => (signal.stopped || signal.cancelled) && listener.stop(), 80);
    listener.onresult = (event) => {
      heard = [...event.results].map((r) => r[0].transcript).join(" ").trim();
      onPartial(heard);
    };
    listener.onerror = (event) => {
      if (event.error === "no-speech" || event.error === "aborted") return;
      clearInterval(watch);
      reject(new Error(event.error));
    };
    listener.onend = () => {
      clearInterval(watch);
      resolve(signal.cancelled ? "" : heard);
    };
    listener.start();
  });
}
