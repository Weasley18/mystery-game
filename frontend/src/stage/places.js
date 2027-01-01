/** Where everyone is, in metres. The bench is towards -Z, the player's seat towards +Z. */
export const PLACES = {
  prosecution: { at: [-1.75, 0.018, -1.1], turn: 0.22 },
  defense: { at: [1.75, 0.018, -1.1], turn: -0.22 },
  judge: { at: [0, 1.06, -8.3], turn: 0 },
  defendant: { at: [4.35, 0.3, -5.0], turn: -0.5 },
  bailiff: { at: [-6.55, 0, -7.6], turn: 0.7 },
};
export const HEAD_HEIGHT = { prosecution: 1.6, defense: 1.66, judge: 1.26, defendant: 1.56, bailiff: 1.7 };
export const headOf = (role) => {
  const place = PLACES[role] ?? PLACES.judge;
  return [place.at[0], place.at[1] + (HEAD_HEIGHT[role] ?? 1.6), place.at[2]];
};
export const WOMEN = new Set(["vale", "crowe", "park", "shah", "ito"]);
export const TABLE = [0, 0.866, -3.55];

const GALLERY = [
  ["g1", -5.72, -2.2, 1], ["g3", -5.72, -0.1, 1], ["g5", -5.72, 1.3, 1],
  ["g2", 5.72, -1.7, -1], ["g4", 5.72, -0.4, -1], ["g6", 5.72, 1.5, -1],
];
export const GALLERY_SEATS = GALLERY.map(([id, x, z, side]) => ({ id, at: [x, 0.02, z], turn: (side * Math.PI) / 2 }));
