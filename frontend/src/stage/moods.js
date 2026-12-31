/** Light and weather for each case. Lamp and window light were baked apart, so both can change live. */
export const MOODS = {
  storm: {
    lamp: [1.0, 0.6, 0.31], lampPower: 2.7,
    window: [0.42, 0.58, 1.0], windowPower: 1.1,
    sky: ["#0a1222", "#1d2b45"], weather: 1, haze: "#0c0f16", rim: "#7fa4ff", globe: "#ffcb8a",
  },
  orbit: {
    lamp: [0.86, 0.86, 1.0], lampPower: 2.1,
    window: [0.4, 0.72, 1.0], windowPower: 2.4,
    sky: ["#01030a", "#0b1c3c"], weather: 2, haze: "#080c14", rim: "#6fd0ff", globe: "#dfe9ff",
  },
  snow: {
    lamp: [1.0, 0.66, 0.4], lampPower: 2.8,
    window: [0.62, 0.7, 1.0], windowPower: 1.6,
    sky: ["#141a30", "#46557c"], weather: 3, haze: "#10121b", rim: "#b9c9ff", globe: "#ffd9a6",
  },
};
export const moodOf = (name) => MOODS[name] ?? MOODS.storm;
