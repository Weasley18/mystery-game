/** Exhibits and case files, built in code. Everything sits with its base at y = 0. */
import * as THREE from "three";

const std = (options) => new THREE.MeshStandardMaterial({ roughness: 0.55, ...options });
const brass = () => std({ color: "#c79a4b", metalness: 1, roughness: 0.3 });
const glass = () =>
  new THREE.MeshPhysicalMaterial({
    color: "#cfe8d8", roughness: 0.04, transparent: true, opacity: 0.34, clearcoat: 1, side: THREE.DoubleSide, depthWrite: false,
  });

function mesh(geometry, material, { at = [0, 0, 0], turn = [0, 0, 0] } = {}) {
  const m = new THREE.Mesh(geometry, material);
  m.position.set(...at);
  m.rotation.set(...turn);
  m.castShadow = true;
  m.receiveShadow = true;
  return m;
}
const lathe = (points, segments = 28) =>
  new THREE.LatheGeometry(points.map(([x, y]) => new THREE.Vector2(x, y)), segments);

function slab(w, h, d, r = 0.008) {
  const s = new THREE.Shape();
  const x = w / 2;
  const y = d / 2;
  s.moveTo(-x + r, -y);
  s.lineTo(x - r, -y).quadraticCurveTo(x, -y, x, -y + r);
  s.lineTo(x, y - r).quadraticCurveTo(x, y, x - r, y);
  s.lineTo(-x + r, y).quadraticCurveTo(-x, y, -x, y - r);
  s.lineTo(-x, -y + r).quadraticCurveTo(-x, -y, -x + r, -y);
  const g = new THREE.ExtrudeGeometry(s, { depth: h, bevelEnabled: true, bevelSize: h * 0.12, bevelThickness: h * 0.12, bevelSegments: 2, curveSegments: 6 });
  g.rotateX(-Math.PI / 2);
  g.translate(0, h * 0.12, 0);
  return g;
}

/** A printed face: `draw(ctx, w, h)` on a plane. */
function print(w, d, draw, { at = [0, 0.001, 0], turn = [-Math.PI / 2, 0, 0], px = 1024, ...options } = {}) {
  const canvas = document.createElement("canvas");
  canvas.width = px;
  canvas.height = Math.round((px * d) / w);
  const c = canvas.getContext("2d");
  draw(c, canvas.width, canvas.height);
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;
  const m = mesh(new THREE.PlaneGeometry(w, d), std({ map, roughness: 0.85, ...options }), { at, turn });
  m.castShadow = false;
  return m;
}

function paper(c, w, h, tint = "#d8ccae") {
  c.fillStyle = tint;
  c.fillRect(0, 0, w, h);
  for (let i = 0; i < 900; i += 1) {
    c.fillStyle = `rgba(90,60,30,${Math.random() * 0.05})`;
    c.fillRect(Math.random() * w, Math.random() * h, 1 + Math.random() * 5, 1);
  }
}
const SERIF = '"Playfair Display", Georgia, serif';
const SANS = '"Source Sans 3", system-ui, sans-serif';

const makers = {
  vial() {
    const g = new THREE.Group();
    const body = mesh(lathe([[0, 0], [0.032, 0], [0.036, 0.006], [0.036, 0.085], [0.034, 0.092], [0.03, 0.088], [0.031, 0.01], [0, 0.007]]), glass(), { at: [0, 0.037, 0], turn: [0, 0.4, Math.PI / 2] });
    g.add(body);
    g.add(mesh(lathe([[0, 0], [0.029, 0], [0.03, 0.034], [0, 0.036]]), std({ color: "#5b7a1c", roughness: 0.2, transparent: true, opacity: 0.85, emissive: "#25380a", emissiveIntensity: 0.5 }), { at: [0.0, 0.034, 0.0], turn: [0, 0.4, Math.PI / 2] }));
    g.add(mesh(lathe([[0, 0], [0.017, 0.002], [0.02, 0.03], [0, 0.034]]), std({ color: "#6b4a2c", roughness: 0.95 }), { at: [0.12, 0.014, 0.05], turn: [0.5, 0.2, 1.3] }));
    for (let i = 0; i < 11; i += 1) {
      const a = i * 2.4;
      const s = new THREE.Shape([new THREE.Vector2(0, 0), new THREE.Vector2(0.016 + (i % 3) * 0.006, 0.004), new THREE.Vector2(0.007, 0.017 + (i % 4) * 0.004)]);
      const shard = new THREE.ExtrudeGeometry(s, { depth: 0.0018, bevelEnabled: false });
      g.add(mesh(shard, glass(), { at: [-0.08 + Math.cos(a) * (0.03 + i * 0.004), 0.003, Math.sin(a) * (0.03 + i * 0.004)], turn: [-Math.PI / 2 + (i % 5) * 0.09, 0, a] }));
    }
    const pool = mesh(new THREE.CircleGeometry(0.045, 32), std({ color: "#4d6a16", roughness: 0.08, transparent: true, opacity: 0.6 }), { at: [-0.07, 0.0015, 0.01], turn: [-Math.PI / 2, 0, 0] });
    pool.scale.set(1.25, 0.8, 1);
    g.add(pool);
    return g;
  },
  ledger() {
    const g = new THREE.Group();
    g.add(mesh(slab(0.46, 0.014, 0.32), std({ color: "#4a1716", roughness: 0.55 })));
    const page = (side) => {
      const geometry = new THREE.PlaneGeometry(0.215, 0.3, 24, 1);
      const p = geometry.attributes.position;
      for (let i = 0; i < p.count; i += 1) {
        const t = (p.getX(i) / 0.215 + 0.5) * (side < 0 ? -1 : 1) + (side < 0 ? 1 : 0);
        p.setZ(i, 0.022 * Math.sin(Math.min(1, t * 1.15) * Math.PI) * (1 - t * 0.4) + 0.012);
      }
      geometry.computeVertexNormals();
      const face = print(0.215, 0.3, (c, w, h) => {
        paper(c, w, h);
        c.strokeStyle = "rgba(70,100,140,.4)";
        c.lineWidth = 2;
        for (let y = h * 0.16; y < h * 0.95; y += h * 0.047) { c.beginPath(); c.moveTo(w * 0.05, y); c.lineTo(w * 0.95, y); c.stroke(); }
        c.strokeStyle = "rgba(160,50,40,.55)";
        c.beginPath(); c.moveTo(w * 0.7, h * 0.08); c.lineTo(w * 0.7, h * 0.95); c.stroke();
        c.fillStyle = "#2a2018";
        c.font = `italic 700 ${w * 0.085}px ${SERIF}`;
        c.fillText(side < 0 ? "Harrington Estate" : "Debts outstanding", w * 0.08, h * 0.1);
        c.font = `italic ${w * 0.058}px ${SERIF}`;
        const rows = side < 0
          ? [["Wine merchant", "212"], ["Roof repairs", "1,480"], ["Stables", "365"], ["Physician", "90"], ["Household", "740"]]
          : [["E. Crowe, loan", "18,000"], ["E. Crowe, loan", "22,500"], ["E. Crowe, interest", "3,140"], ["Repaid", "0"]];
        rows.forEach(([a, b], i) => { const y = h * (0.2 + i * 0.094); c.fillText(a, w * 0.08, y); c.fillText(b, w * 0.73, y); });
        if (side > 0) { c.strokeStyle = "#a3231d"; c.lineWidth = 7; c.beginPath(); c.ellipse(w * 0.48, h * 0.33, w * 0.47, h * 0.2, -0.04, 0, 7); c.stroke(); }
      });
      face.geometry = geometry;
      face.position.set(side * 0.1085, 0.012, 0);
      return face;
    };
    g.add(page(-1), page(1));
    for (const s of [-1, 1]) g.add(mesh(slab(0.212, 0.007, 0.296, 0.003), std({ color: "#d9ccab", roughness: 0.95 }), { at: [s * 0.108, 0.012, 0] }));
    return g;
  },
  footprint() {
    const g = new THREE.Group();
    g.add(mesh(slab(0.2, 0.035, 0.37, 0.05), std({ color: "#a89f8d", roughness: 0.95 })));
    g.add(print(0.17, 0.34, (c, w, h) => {
      c.clearRect(0, 0, w, h);
      c.fillStyle = "rgba(58,46,34,.92)";
      c.beginPath(); c.ellipse(w * 0.5, h * 0.3, w * 0.36, h * 0.25, 0, 0, 7); c.fill();
      c.beginPath(); c.ellipse(w * 0.52, h * 0.8, w * 0.27, h * 0.135, 0, 0, 7); c.fill();
      c.fillRect(w * 0.33, h * 0.45, w * 0.33, h * 0.22);
      c.globalCompositeOperation = "destination-out";
      c.lineWidth = h * 0.012;
      for (let y = h * 0.08; y < h * 0.95; y += h * 0.042) {
        c.beginPath();
        for (let x = 0; x <= w; x += w / 10) c.lineTo(x, y + ((x / (w / 10)) % 2 ? h * 0.012 : 0));
        c.stroke();
      }
    }, { at: [0, 0.0442, 0], transparent: true, px: 512 }));
    g.add(mesh(slab(0.03, 0.004, 0.37, 0.002), std({ color: "#e5c94a", roughness: 0.6 }), { at: [0.13, 0, 0] }));
    return g;
  },
  badge() {
    return card(["HELIX STATION", "ACCESS LOG", "R. PARK   MAINT. BAY", "02:14:07   GRANTED"], "#12324a", "#7fe3ff", true);
  },
  tool() {
    const g = new THREE.Group();
    const grip = std({ color: "#20262b", roughness: 0.75 });
    const shell = std({ color: "#d0781f", roughness: 0.45 });
    g.add(mesh(slab(0.12, 0.045, 0.2, 0.02), shell));
    g.add(mesh(slab(0.07, 0.038, 0.17, 0.02), grip, { at: [0, 0.003, 0.17] }));
    g.add(print(0.088, 0.06, (c, w, h) => {
      c.fillStyle = "#04130d"; c.fillRect(0, 0, w, h);
      c.fillStyle = "#5dffa0"; c.font = `700 ${h * 0.17}px monospace`;
      c.fillText("SN HX-0417", w * 0.07, h * 0.25); c.fillText("R. PARK", w * 0.07, h * 0.5);
      c.fillStyle = "#ff6a4d"; c.fillText("O2 SCRUB FAULT", w * 0.07, h * 0.8);
    }, { at: [0, 0.0565, -0.045], px: 512, emissive: "#ffffff", emissiveIntensity: 0 }));
    for (let i = 0; i < 6; i += 1) g.add(mesh(lathe([[0, 0], [0.009, 0], [0.008, 0.006], [0, 0.007]], 16), std({ color: i === 2 ? "#c23b22" : "#3b444b" }), { at: [-0.03 + (i % 3) * 0.03, 0.055, 0.02 + Math.floor(i / 3) * 0.028] }));
    const steel = std({ color: "#b8c0c6", metalness: 1, roughness: 0.3 });
    g.add(mesh(lathe([[0, 0], [0.012, 0], [0.01, 0.05], [0.004, 0.075], [0.003, 0.12], [0, 0.124]], 18), steel, { at: [0, 0.026, -0.1], turn: [-Math.PI / 2, 0, 0] }));
    return g;
  },
  patch() {
    const g = new THREE.Group();
    g.add(mesh(slab(0.25, 0.012, 0.35, 0.02), std({ color: "#15181c", roughness: 0.35 })));
    const screen = print(0.226, 0.32, (c, w, h) => {
      c.fillStyle = "#07131f"; c.fillRect(0, 0, w, h);
      c.fillStyle = "#8fd8ff"; c.font = `700 ${w * 0.066}px ${SANS}`; c.fillText("FIRMWARE 4.2.1", w * 0.07, h * 0.09);
      c.fillStyle = "#ff9b6b"; c.font = `700 ${w * 0.052}px ${SANS}`; c.fillText("STATUS: NOT APPLIED", w * 0.07, h * 0.15);
      c.fillStyle = "#c9dbe8"; c.font = `${w * 0.045}px ${SANS}`;
      ["Known issue 118", "Scrubber controller may halt", "under sustained load.", "", "Severity: critical", "Reported: 41 days ago", "Assigned: Cmdr. Holt", "", "Fix included in this release.", "Installation deferred."].forEach((t, i) => c.fillText(t, w * 0.07, h * (0.25 + i * 0.062)));
    }, { at: [0, 0.0155, 0], roughness: 0.2 });
    screen.material.emissiveMap = screen.material.map;
    screen.material.emissive = new THREE.Color("#ffffff");
    screen.material.emissiveIntensity = 0.55;
    g.add(screen);
    return g;
  },
  keycard() {
    return card(["MUNICIPAL GALLERY", "NOAH BELL", "CURATOR", "EAST WING   23:41"], "#efe9dc", "#7a2430", false);
  },
  camera() {
    const g = new THREE.Group();
    const white = std({ color: "#d9dcdd", roughness: 0.4 });
    const dark = std({ color: "#121416", roughness: 0.3 });
    g.add(mesh(lathe([[0, 0], [0.065, 0], [0.065, 0.012], [0.05, 0.02], [0.016, 0.026], [0.014, 0.09], [0, 0.09]]), white));
    const body = new THREE.Group();
    body.add(mesh(lathe([[0, 0], [0.048, 0], [0.056, 0.012], [0.056, 0.2], [0.05, 0.212], [0.046, 0.212], [0.044, 0.196], [0, 0.196]]), white, { turn: [Math.PI / 2, 0, 0], at: [0, 0, -0.09] }));
    body.add(mesh(new THREE.SphereGeometry(0.03, 24, 16), new THREE.MeshPhysicalMaterial({ color: "#0b1524", roughness: 0.05, clearcoat: 1 }), { at: [0, 0, 0.1] }));
    body.add(mesh(new THREE.TorusGeometry(0.036, 0.007, 12, 32), dark, { at: [0, 0, 0.114] }));
    body.add(mesh(slab(0.125, 0.006, 0.24, 0.03), white, { at: [0, 0.056, 0.02] }));
    body.position.set(0, 0.128, 0);
    body.rotation.x = 0.16;
    g.add(body);
    g.add(print(0.05, 0.03, (c, w, h) => { c.fillStyle = "#c23b22"; c.fillRect(0, 0, w, h); c.fillStyle = "#fff"; c.font = `700 ${h * 0.62}px ${SANS}`; c.fillText("CAM 4", w * 0.12, h * 0.72); }, { at: [0.0585, 0.13, 0], turn: [0, Math.PI / 2, 0], px: 256 }));
    return g;
  },
  guest() {
    const g = card(["WINTER EXHIBIT", "GUEST 114", "REPRINTED 15:20", "WATERMARK FLAGGED"], "#dfe6ee", "#274a73", false);
    const cord = new THREE.CatmullRomCurve3([[0, 0.006, -0.1], [-0.06, 0.006, -0.17], [-0.15, 0.006, -0.1], [-0.13, 0.006, 0.05], [-0.17, 0.006, 0.13], [-0.05, 0.006, 0.19], [0.1, 0.006, 0.16], [0.16, 0.006, 0.02], [0.12, 0.006, -0.12], [0.02, 0.008, -0.11]].map((p) => new THREE.Vector3(...p)));
    g.add(mesh(new THREE.TubeGeometry(cord, 90, 0.004, 6), std({ color: "#7a2430", roughness: 0.9 })));
    return g;
  },
};

function card(lines, back, ink, glow) {
  const g = new THREE.Group();
  g.add(mesh(slab(0.16, 0.006, 0.23, 0.016), std({ color: "#f2f2f0", roughness: 0.35 })));
  const face = print(0.146, 0.216, (c, w, h) => {
    c.fillStyle = back; c.fillRect(0, 0, w, h);
    c.fillStyle = ink; c.fillRect(0, 0, w, h * 0.16);
    c.fillStyle = back; c.font = `700 ${w * 0.085}px ${SANS}`; c.textAlign = "center"; c.fillText(lines[0], w / 2, h * 0.105);
    c.strokeStyle = ink; c.lineWidth = 5; c.strokeRect(w * 0.32, h * 0.21, w * 0.36, h * 0.32);
    c.fillStyle = ink; c.globalAlpha = 0.55; c.beginPath(); c.arc(w / 2, h * 0.32, w * 0.085, 0, 7); c.fill(); c.beginPath(); c.ellipse(w / 2, h * 0.53, w * 0.15, h * 0.1, 0, Math.PI, 0); c.fill(); c.globalAlpha = 1;
    c.font = `700 ${w * 0.1}px ${SANS}`; c.fillText(lines[1], w / 2, h * 0.65);
    c.font = `${w * 0.066}px ${SANS}`; c.fillText(lines[2], w / 2, h * 0.735); c.fillStyle = "#c23b22"; c.font = `700 ${w * 0.07}px ${SANS}`; c.fillText(lines[3], w / 2, h * 0.815);
    c.fillStyle = ink; for (let x = w * 0.14; x < w * 0.86; x += w * 0.02) c.fillRect(x, h * 0.87, w * (0.004 + 0.01 * Math.abs(Math.sin(x * 9))), h * 0.07);
  }, { at: [0, 0.0082, 0], roughness: 0.3 });
  if (glow) { face.material.emissiveMap = face.material.map; face.material.emissive = new THREE.Color("#ffffff"); face.material.emissiveIntensity = 0.35; }
  g.add(face);
  return g;
}

/** Exhibit id -> model. Unknown exhibits become a sealed evidence envelope. */
const EXHIBIT = {
  ev_vial: "vial", ev_ledger: "ledger", ev_footprint: "footprint",
  "station_sabotage/ev_badge": "badge", ev_tool: "tool", ev_patch: "patch",
  ev_keycard: "keycard", ev_camera: "camera", "gallery_theft/ev_badge": "guest",
};

export function buildExhibit(caseId, id) {
  const maker = makers[EXHIBIT[`${caseId}/${id}`] ?? EXHIBIT[id]];
  return maker ? maker() : envelope();
}

function envelope() {
  const g = new THREE.Group();
  g.add(mesh(slab(0.24, 0.012, 0.32, 0.004), std({ color: "#b48a57", roughness: 0.95 })));
  g.add(print(0.22, 0.3, (c, w, h) => {
    paper(c, w, h, "#b98f5c");
    c.strokeStyle = "#7c1f1f"; c.lineWidth = 9; c.strokeRect(w * 0.12, h * 0.38, w * 0.76, h * 0.2);
    c.fillStyle = "#7c1f1f"; c.textAlign = "center"; c.font = `700 ${w * 0.15}px ${SANS}`; c.fillText("EVIDENCE", w / 2, h * 0.515);
  }, { at: [0, 0.0155, 0] }));
  return g;
}

/** A case file with a printed cover. `open` is animated by the caller. */
export function buildFolder({ title, level, setting, locked }) {
  const g = new THREE.Group();
  const hue = locked ? "#5c5347" : "#b58a56";
  g.add(mesh(slab(0.25, 0.007, 0.34, 0.006), std({ color: hue, roughness: 0.9 })));
  for (let i = 0; i < 5; i += 1) g.add(mesh(slab(0.232, 0.0022, 0.315, 0.002), std({ color: "#eee3c9", roughness: 0.95 }), { at: [(i % 2) * 0.004 - 0.002, 0.009 + i * 0.003, (i % 3) * 0.003], turn: [0, (i - 2) * 0.012, 0] }));
  const cover = new THREE.Group();
  cover.position.set(-0.125, 0.026, 0);
  const lid = mesh(slab(0.25, 0.005, 0.34, 0.006), std({ color: hue, roughness: 0.9 }), { at: [0.125, 0, 0] });
  cover.add(lid);
  cover.add(print(0.243, 0.332, (c, w, h) => {
    paper(c, w, h, locked ? "#5f564a" : "#bd925d");
    c.strokeStyle = "rgba(50,25,12,.55)"; c.lineWidth = 5; c.strokeRect(w * 0.06, h * 0.045, w * 0.88, h * 0.91);
    c.fillStyle = "#efe3c6"; c.fillRect(w * 0.13, h * 0.13, w * 0.74, h * 0.4); c.strokeRect(w * 0.13, h * 0.13, w * 0.74, h * 0.4);
    c.fillStyle = "#2c1d14"; c.textAlign = "center";
    c.font = `700 ${w * 0.052}px ${SANS}`; c.fillText(`CASE FILE  No. ${level}`, w / 2, h * 0.19);
    c.font = `700 ${w * 0.094}px ${SERIF}`;
    wrap(c, title, w * 0.66).forEach((t, i) => c.fillText(t, w / 2, h * (0.285 + i * 0.075)));
    c.fillStyle = "#5a4636"; c.font = `italic ${w * 0.047}px ${SERIF}`;
    wrap(c, setting, w * 0.68).slice(0, 2).forEach((t, i) => c.fillText(t, w / 2, h * (0.45 + i * 0.038)));
    c.save(); c.translate(w * 0.5, h * 0.73); c.rotate(-0.16);
    c.strokeStyle = c.fillStyle = locked ? "rgba(225,205,170,.75)" : "rgba(140,28,28,.86)"; c.lineWidth = 9; c.strokeRect(-w * 0.31, -h * 0.062, w * 0.62, h * 0.124);
    c.font = `700 ${w * 0.115}px ${SANS}`; c.fillText(locked ? "SEALED" : "OPEN CASE", 0, h * 0.033); c.restore();
  }, { at: [0.125, 0.0068, 0] }));
  g.add(cover);
  if (locked) {
    const ribbon = std({ color: "#5d1219", roughness: 0.6 });
    g.add(mesh(new THREE.BoxGeometry(0.256, 0.0016, 0.02), ribbon, { at: [0, 0.0362, 0.1] }));
    g.add(mesh(lathe([[0, 0], [0.026, 0], [0.029, 0.004], [0.024, 0.008], [0.014, 0.0066], [0, 0.0066]], 26), std({ color: "#7d1820", roughness: 0.35 }), { at: [0, 0.036, 0.1] }));
  }
  g.userData.cover = cover;
  return g;
}

function wrap(c, text, width) {
  const lines = [""];
  for (const word of text.split(" ")) {
    const next = `${lines.at(-1)} ${word}`.trim();
    if (c.measureText(next).width > width && lines.at(-1)) lines.push(word);
    else lines[lines.length - 1] = next;
  }
  return lines;
}

export function buildGavel() {
  const wood = std({ color: "#5a2c16", roughness: 0.32 });
  const g = new THREE.Group();
  const head = [[0, -0.062], [0.03, -0.062], [0.036, -0.056], [0.036, -0.04], [0.031, -0.036], [0.031, 0.036], [0.036, 0.04], [0.036, 0.056], [0.03, 0.062], [0, 0.062]];
  g.add(mesh(lathe(head), wood, { at: [0, 0.036, 0], turn: [Math.PI / 2, 0, 0] }));
  g.add(mesh(new THREE.CylinderGeometry(0.0325, 0.0325, 0.02, 28), brass(), { at: [0, 0.036, 0], turn: [Math.PI / 2, 0, 0] }));
  g.add(mesh(lathe([[0, 0], [0.008, 0], [0.007, 0.05], [0.011, 0.14], [0.013, 0.19], [0.009, 0.215], [0.012, 0.225], [0, 0.23]], 18), wood, { at: [0.02, 0.036, 0], turn: [0, 0, -Math.PI / 2] }));
  return g;
}
export const buildBlock = () => mesh(lathe([[0, 0], [0.07, 0], [0.074, 0.006], [0.07, 0.02], [0.06, 0.024], [0, 0.024]], 32), std({ color: "#4a2412", roughness: 0.35 }));
