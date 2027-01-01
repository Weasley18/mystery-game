/** Expressions, in ARKit shape names. Intensity scales them; speech layers on top. */
const both = (name, value) => ({ [`${name}Left`]: value, [`${name}Right`]: value });

export const FACES = {
  neutral: {},
  measured: { ...both("browDown", 0.12) },
  confident: { ...both("browOuterUp", 0.16), ...both("mouthSmile", 0.2), ...both("cheekSquint", 0.12), ...both("eyeSquint", 0.12) },
  indignant: { ...both("browDown", 0.9), ...both("noseSneer", 0.5), ...both("eyeWide", 0.2), ...both("mouthFrown", 0.35) },
  scornful: { browDownLeft: 0.55, browOuterUpRight: 0.7, noseSneerLeft: 0.55, mouthSmileRight: 0.32, ...both("eyeSquint", 0.4) },
  grave: { browInnerUp: 0.35, ...both("browDown", 0.25), ...both("mouthFrown", 0.35), ...both("eyeSquint", 0.18) },
  urgent: { ...both("eyeWide", 0.5), browInnerUp: 0.4, ...both("browOuterUp", 0.5), ...both("mouthStretch", 0.18) },
  sympathetic: { browInnerUp: 0.75, ...both("mouthSmile", 0.14), ...both("eyeSquint", 0.16) },
  hushed: { ...both("browDown", 0.3), ...both("eyeSquint", 0.35) },
  triumphant: { ...both("mouthSmile", 0.62), ...both("cheekSquint", 0.45), ...both("browOuterUp", 0.4) },
  rattled: { browInnerUp: 0.75, ...both("eyeWide", 0.4), ...both("mouthStretch", 0.3), ...both("mouthFrown", 0.22) },
  // Reactions of people who are listening
  attentive: { browInnerUp: 0.12, ...both("eyeSquint", 0.08) },
  doubtful: { browDownLeft: 0.35, browOuterUpRight: 0.35, ...both("mouthPress", 0.35) },
  afraid: { browInnerUp: 0.65, ...both("mouthFrown", 0.35), ...both("eyeWide", 0.12) },
  stern: { ...both("browDown", 0.4), ...both("mouthPress", 0.25), ...both("mouthFrown", 0.15) },
};
const STRENGTH = { 1: 0.65, 2: 1, 3: 1.3 };
export const strengthOf = (intensity) => STRENGTH[intensity] ?? 1;

/** Which mocap performance carries each emotion. */
export const TALK = {
  measured: ["talk_measured", "talk_measured2"],
  confident: ["talk_confident", "talk_confident2"],
  indignant: ["talk_indignant"],
  scornful: ["talk_scornful"],
  grave: ["talk_grave"],
  urgent: ["talk_urgent"],
  sympathetic: ["talk_sympathetic"],
  hushed: ["talk_hushed"],
  triumphant: ["talk_triumphant"],
  rattled: ["talk_rattled"],
};
