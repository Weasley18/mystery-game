/**
 * Text -> mouth shapes.
 *
 * Rules, not a dictionary: letters are mapped to the 14 visemes the characters
 * are modelled with, each with a rough spoken length. The player stretches the
 * result over the time the voice is actually sounding, so lips close in pauses.
 */

export const VISEMES = ["PP", "FF", "TH", "DD", "KK", "CH", "SS", "nn", "RR", "aa", "E", "I", "O", "U"];
const INDEX = Object.fromEntries(VISEMES.map((name, i) => [name, i]));

const LENGTH = {
  PP: 0.8, FF: 0.9, TH: 0.8, DD: 0.65, KK: 0.75, CH: 1, SS: 1, nn: 0.75, RR: 0.8,
  aa: 1.5, E: 1.3, I: 1.2, O: 1.5, U: 1.35,
};

// Longest match first.
const RULES = [
  ["tion", ["CH", "nn"]], ["sion", ["CH", "nn"]], ["ight", ["aa", "I", "DD"]], ["ough", ["O"]],
  ["tch", ["CH"]], ["sch", ["SS", "KK"]],
  ["th", ["TH"]], ["sh", ["CH"]], ["ch", ["CH"]], ["ph", ["FF"]], ["wh", ["U"]], ["ck", ["KK"]],
  ["ng", ["nn"]], ["qu", ["KK", "U"]], ["kn", ["nn"]], ["wr", ["RR"]],
  ["oo", ["U"]], ["ee", ["I"]], ["ea", ["I"]], ["ie", ["I"]], ["ei", ["E"]], ["ai", ["E"]], ["ay", ["E"]],
  ["ou", ["aa", "U"]], ["ow", ["O"]], ["oa", ["O"]], ["oi", ["O", "I"]], ["oy", ["O", "I"]],
  ["au", ["O"]], ["aw", ["O"]], ["ew", ["U"]], ["ue", ["U"]],
  ["er", ["RR"]], ["ir", ["RR"]], ["ur", ["RR"]], ["ar", ["aa", "RR"]], ["or", ["O", "RR"]],
  ["a", ["aa"]], ["e", ["E"]], ["i", ["I"]], ["o", ["O"]], ["u", ["aa"]], ["y", ["I"]],
  ["b", ["PP"]], ["p", ["PP"]], ["m", ["PP"]], ["f", ["FF"]], ["v", ["FF"]],
  ["t", ["DD"]], ["d", ["DD"]], ["n", ["nn"]], ["l", ["nn"]], ["r", ["RR"]],
  ["k", ["KK"]], ["g", ["KK"]], ["c", ["KK"]], ["x", ["KK", "SS"]], ["q", ["KK"]],
  ["s", ["SS"]], ["z", ["SS"]], ["j", ["CH"]], ["w", ["U"]], ["h", []],
];
const DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];

function wordShapes(word) {
  let rest = word.toLowerCase().replace(/[0-9]/g, (d) => DIGITS[d]).replace(/[^a-z]/g, "");
  if (rest.length > 3) rest = rest.replace(/e$/, "");
  const out = [];
  while (rest) {
    const rule = RULES.find(([letters]) => rest.startsWith(letters));
    if (rule) for (const name of rule[1]) if (out.at(-1) !== name) out.push(name);
    rest = rest.slice(rule ? rule[0].length : 1);
  }
  return out;
}

/** `{ shapes: [{ index, from, to }], words: [{ from, to, start, end }] }`, times 0..1. */
export function mouthScript(text) {
  const shapes = [];
  const words = [];
  let clock = 0;
  for (const match of text.matchAll(/\S+/g)) {
    const from = clock;
    for (const name of wordShapes(match[0])) {
      shapes.push({ index: INDEX[name], from: clock, to: (clock += LENGTH[name]) });
    }
    if (clock === from) clock += 0.6;
    words.push({ from, to: clock, start: match.index, end: match.index + match[0].length });
    clock += 0.12;
  }
  const total = clock || 1;
  for (const item of [...shapes, ...words]) {
    item.from /= total;
    item.to /= total;
  }
  return { shapes, words, weight: total };
}

/** Seconds of actual sound a line usually takes. Refined once the audio is complete. */
export const expectedSeconds = (script, pace = 1) => (script.weight * 0.074) / pace;
