// The rally day's pieces in the 3D view (viewer3d.js), as low-poly shapes in the colours of the game's: the builder
// draws the game's own meshes, whose plain boxes the Stage IR has (export/rally_objects.py _stand_in). A shape is made
// to the size of that box, in its template's frame: a sign's front is +z, a vehicle's nose +x, y up (metres). What
// has no shape here stays as the Stage IR has it.
import * as THREE from "three";

const PAINT = { white: 0xf2f2f2, gray: 0x757f81, black: 0x26282a, blue: 0x1f5f99, red: 0xa82020, beige: 0xb5a78f, brown: 0x5d3b17, yellow: 0xe8b82b, green: 0x1b6b2a, orange: 0xf4793a }; // rally_kinds.js RALLY_PAINT
const GLASS = 0x2b3740,
  DARK = 0x24282b,
  HUB = 0xb9c0c4,
  LAMP = 0xfff3c4,
  TAIL = 0xb71c1c,
  WOOD = 0xb08d5a,
  METAL = 0xb9bfc3,
  RED = 0xd32f2f,
  WHITE = 0xf2f2f2,
  BEACON = 0x1e66ff;

// a mesh put together from coloured, flat-shaded parts
class Parts {
  constructor() {
    this.pos = [];
    this.col = [];
  }
  tri(a, b, c, color) {
    const k = new THREE.Color(color);
    for (const p of [a, b, c]) {
      this.pos.push(...p);
      this.col.push(k.r, k.g, k.b);
    }
    return this;
  }
  quad(a, b, c, d, color) {
    return this.tri(a, b, c, color).tri(a, c, d, color);
  }
  box(x0, x1, y0, y1, z0, z1, color) {
    return this.loft([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], z0, z1, color);
  }
  // an outline in x, y (counter-clockwise) drawn out from z0 to z1; a point's third number: how wide it is there (1: all)
  loft(outline, z0, z1, color) {
    const mid = (z0 + z1) / 2,
      half = (z1 - z0) / 2;
    const at = ([x, y, w = 1], s) => [x, y, mid + s * half * w];
    const n = outline.length;
    for (let i = 0; i < n; i++) {
      const p = outline[i],
        q = outline[(i + 1) % n];
      this.quad(at(p, 1), at(p, -1), at(q, -1), at(q, 1), color);
    }
    const flat = outline.map(([x, y]) => new THREE.Vector2(x, y));
    for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(flat, [])) {
      this.tri(at(outline[a], 1), at(outline[b], 1), at(outline[c], 1), color);
      this.tri(at(outline[a], -1), at(outline[c], -1), at(outline[b], -1), color);
    }
    return this;
  }
  // a round one standing on (x, z), its radius r0 at the foot and r1 at the top
  post(x, z, y0, y1, r0, r1, color, n = 8) {
    const at = (i, r, y) => [x + r * Math.cos((2 * Math.PI * i) / n), y, z + r * Math.sin((2 * Math.PI * i) / n)];
    for (let i = 0; i < n; i++) {
      this.quad(at(i, r0, y0), at(i, r1, y1), at(i + 1, r1, y1), at(i + 1, r0, y0), color);
      this.tri([x, y1, z], at(i + 1, r1, y1), at(i, r1, y1), color);
    }
    return this;
  }
  // a wheel (or a bale lying down): round about z
  wheel(x, y, z0, z1, r, color, n = 12) {
    const ring = Array.from({ length: n }, (_, i) => [x + r * Math.cos((2 * Math.PI * i) / n), y + r * Math.sin((2 * Math.PI * i) / n)]);
    return this.loft(ring, z0, z1, color);
  }
  geometry() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.col, 3));
    g.computeVertexNormals(); // no vertex is shared: flat
    return g;
  }
}

// --- vehicles: outlines in parts of the length (0 the tail, 1 the nose) and of the height, widest at the belt ---
const CARS = {
  sedan: { hood: [[0.93, 0.6], [0.71, 0.69], [0.17, 0.71], [0.03, 0.68]], cabin: [[0.17, 0.7], [0.73, 0.68], [0.55, 0.97], [0.31, 0.97]], wheels: [0.2, 0.8] },
  hatchback: { hood: [[0.93, 0.58], [0.72, 0.67], [0.03, 0.69]], cabin: [[0.02, 0.68], [0.76, 0.66], [0.54, 0.97], [0.12, 0.97]], wheels: [0.17, 0.81] },
  estate: { hood: [[0.93, 0.6], [0.71, 0.69], [0.02, 0.71]], cabin: [[0.02, 0.7], [0.73, 0.68], [0.55, 0.97], [0.1, 0.97]], wheels: [0.2, 0.8] },
  mpv: { hood: [[0.95, 0.52], [0.83, 0.58], [0.01, 0.6]], cabin: [[0.01, 0.59], [0.86, 0.57], [0.62, 0.97], [0.06, 0.97]], wheels: [0.17, 0.81] },
  suv: { hood: [[0.95, 0.6], [0.74, 0.67], [0.02, 0.69]], cabin: [[0.03, 0.68], [0.76, 0.66], [0.57, 0.96], [0.12, 0.96]], wheels: [0.19, 0.81] },
};
function frame([x0, x1, y0, y1, z0, z1]) {
  const X = (u) => x0 + u * (x1 - x0),
    Y = (v) => y0 + v * (y1 - y0);
  const half = ((z1 - z0) / 2) * 0.9; // the mirrors stand out of the rest
  return { X, Y, half, all: (z1 - z0) / 2, on: (pts) => pts.map(([u, v, w]) => [X(u), Y(v), w]) };
}
function wheels(p, f, at, r, n = 12) {
  for (const u of at)
    for (const s of [-1, 1]) {
      const z = (k) => s * (f.half + k);
      p.wheel(f.X(u), r, Math.min(z(-0.24), z(0.02)), Math.max(z(-0.24), z(0.02)), r, DARK, n);
      p.wheel(f.X(u), r, Math.min(z(0), z(0.04)), Math.max(z(0), z(0.04)), r * 0.6, HUB, n);
    }
}
// lamps at the corners, a mirror on each side
function trimmed(p, f, front, back, mirror, color) {
  for (const s of [-1, 1]) {
    const side = (a, b) => [Math.min(s * a, s * b), Math.max(s * a, s * b)];
    p.box(f.X(front[0]) - 0.12, f.X(front[0]) + 0.03, f.Y(front[1]), f.Y(front[2]), ...side(f.half * 0.55, f.half * 0.93), LAMP);
    p.box(f.X(back[0]) - 0.02, f.X(back[0]) + 0.08, f.Y(back[1]), f.Y(back[2]), ...side(f.half * 0.72, f.half * 1.005), TAIL);
    p.box(f.X(mirror[0]) - 0.06, f.X(mirror[0]) + 0.06, f.Y(mirror[1]), f.Y(mirror[1]) + 0.16, ...side(f.half * 0.94, f.all), color);
  }
}
function car(box, model, color, roof = color) {
  const p = new Parts(),
    f = frame(box),
    { hood, cabin, wheels: at } = CARS[model];
  const r = 0.21 * (f.Y(1) - f.Y(0)) + (model === "mpv" || model === "suv" ? 0 : 0.02);
  p.box(f.X(0.02), f.X(0.98), f.Y(0.12), f.Y(0.26), -f.half * 0.96, f.half * 0.96, DARK); // the sills
  p.loft(f.on([[0, 0.24, 0.94], [0.99, 0.24, 0.9], [1, 0.42, 0.88], ...hood, [0, 0.5, 0.95]]), -f.half, f.half, color);
  const narrow = cabin.map(([u, v], i) => [u, v, i < 2 ? 0.93 : 0.76]);
  p.loft(f.on(narrow), -f.half, f.half, GLASS);
  const [, , b, a] = cabin;
  p.loft(f.on([[a[0] - 0.015, a[1] - 0.02, 0.8], [b[0] + 0.015, b[1] - 0.02, 0.8], [b[0] - 0.03, 1, 0.72], [a[0] + 0.03, 1, 0.72]]), -f.half, f.half, roof);
  trimmed(p, f, [0.985, 0.44, 0.54], [0, 0.48, 0.62], [cabin[1][0] - 0.07, cabin[1][1]], color);
  wheels(p, f, at, r);
  return p;
}
const VAN = [[0, 0.17, 0.96], [0.99, 0.17, 0.92], [1, 0.36, 0.9], [0.96, 0.45, 0.94], [0.85, 0.55], [0.73, 0.87, 0.9], [0.62, 0.99, 0.82], [0.05, 0.99, 0.84], [0, 0.93, 0.9], [0, 0.5]];
function van(box, color, windows = false) {
  const p = new Parts(),
    f = frame(box),
    H = f.half;
  p.box(f.X(0.01), f.X(0.99), f.Y(0.1), f.Y(0.19), -H * 0.95, H * 0.95, DARK);
  p.loft(f.on(VAN), -H, H, color);
  // the windscreen on its slope, the cab's windows, and those behind
  const out = 0.015;
  p.quad(...[[0.845, 0.565, 0.9], [0.845, 0.565, -0.9], [0.74, 0.85, -0.8], [0.74, 0.85, 0.8]].map(([u, v, w]) => [f.X(u) + 0.03, f.Y(v) + 0.02, w * H]), GLASS);
  for (const s of [-1, 1]) {
    const pane = (pts) => p.quad(...pts.map(([u, v, w]) => [f.X(u), f.Y(v), s * (H * w + out)]), GLASS);
    pane([[0.63, 0.55, 1], [0.82, 0.55, 1], [0.72, 0.84, 0.92], [0.63, 0.84, 0.92]]);
    if (windows) for (const [a, b] of windows) pane([[a, 0.55, 1], [b, 0.55, 1], [b, 0.84, 0.92], [a, 0.84, 0.92]]);
  }
  p.quad(...[[0.55, -0.7], [0.55, 0.7], [0.85, 0.66], [0.85, -0.66]].map(([v, w]) => [f.X(0) - 0.02, f.Y(v), w * H]), GLASS);
  trimmed(p, f, [0.985, 0.36, 0.43], [0, 0.32, 0.5], [0.8, 0.55], DARK);
  wheels(p, f, [0.2, 0.815], 0.36);
  return p;
}
// the ambulance's liveries: its paint, and the bands along its sides (from, to in height; a second colour: chequered)
const LIVERIES = {
  france: { body: 0xf3c01c, bands: [[0.17, 0.29, WHITE]], star: 0x2a6fc4 },
  monte_carlo: { body: 0xe4e71d, bands: [[0.17, 0.4, RED, 0xe4e71d], [0.42, 0.45, WHITE], [0.45, 0.48, RED]], star: 0x2a6fc4 },
  greece: { body: 0xf3e034, bands: [[0.38, 0.47, 0xe4572e]], star: 0x2a4fb8 },
  spain: { body: 0xf6b81c, bands: [[0.17, 0.28, RED, 0xc6dd2a]], star: RED },
  wales: { body: 0xf0e136, bands: [[0.3, 0.41, 0x1f8a4c, 0xf0e136], [0.41, 0.52, 0xf0e136, 0x1f8a4c]], star: 0x2a6fc4 },
  finland: { body: 0xe84e1c, bands: [[0.17, 0.27, WHITE], [0.53, 0.86, WHITE]], star: WHITE },
  sweden: { body: 0xf4dc2e, bands: [[0.17, 0.36, 0xee6a1f], [0.36, 0.42, 0x2a7d46, 0xf4dc2e], [0.42, 0.48, 0xf4dc2e, 0x2a7d46]], star: 0x2a4fb8 },
  japan: { body: 0xeceff1, bands: [[0.4, 0.43, RED]], star: 0x2e8b57 },
};
function ambulance(box, livery) {
  const { body, bands, star } = LIVERIES[livery] || LIVERIES.france;
  const p = van(box, body, [[0.33, 0.55]]),
    f = frame(box);
  for (const s of [-1, 1]) {
    const on = (u0, u1, v0, v1, color, k = 0.008) => {
      const w = (v) => s * (f.half * (v > 0.5 ? 1 - (v - 0.5) * 0.2 : 0.96 + (v - 0.17) * 0.12) + k);
      p.quad([f.X(u0), f.Y(v0), w(v0)], [f.X(u1), f.Y(v0), w(v0)], [f.X(u1), f.Y(v1), w(v1)], [f.X(u0), f.Y(v1), w(v1)], color);
    };
    for (const [v0, v1, a, b] of bands) {
      const end = v0 > 0.5 ? 0.6 : 0.92,
        n = b === undefined ? 1 : 12;
      for (let i = 0; i < n; i++) on((i * end) / n, ((i + 1) * end) / n, v0, v1, i % 2 ? b : a);
    }
    on(0.14, 0.17, 0.6, 0.78, star, 0.014); // the star of life, as a cross
    on(0.115, 0.195, 0.66, 0.72, star, 0.014);
  }
  return p;
}
function motorhome(box, color) {
  const p = new Parts(),
    f = frame(box),
    H = f.half;
  p.box(f.X(0.01), f.X(0.99), f.Y(0.1), f.Y(0.17), -H * 0.95, H * 0.95, DARK);
  p.loft(f.on([[0, 0.15], [0.7, 0.15], [0.7, 0.62], [0.97, 0.66], [0.9, 0.85], [0.72, 0.97], [0.5, 0.95], [0.12, 1], [0, 0.93]]), -H, H, color);
  p.loft(f.on([[0.7, 0.15], [0.99, 0.15, 0.95], [1, 0.32, 0.9], [0.96, 0.4, 0.95], [0.89, 0.46], [0.7, 0.46]]), -H * 0.94, H * 0.94, color);
  p.loft(f.on([[0.7, 0.45], [0.9, 0.45], [0.83, 0.65, 0.92], [0.7, 0.65, 0.92]]), -H * 0.92, H * 0.92, GLASS);
  for (const s of [-1, 1])
    for (const [a, b] of [[0.08, 0.24], [0.4, 0.56]])
      p.quad(...[[a, 0.5], [b, 0.5], [b, 0.72], [a, 0.72]].map(([u, v]) => [f.X(u), f.Y(v), s * (H + 0.012)]), GLASS);
  trimmed(p, f, [0.985, 0.28, 0.35], [0, 0.25, 0.4], [0.87, 0.46], DARK);
  wheels(p, f, [0.22, 0.83], 0.36);
  return p;
}
function tractor(box, color) {
  const p = new Parts(),
    f = frame(box),
    W = f.all;
  p.loft(f.on([[0.42, 0.28], [0.95, 0.28], [0.98, 0.4], [0.94, 0.55], [0.42, 0.6]]), -W * 0.34, W * 0.34, color); // the bonnet
  p.box(f.X(0.12), f.X(0.5), f.Y(0.25), f.Y(0.42), -W * 0.4, W * 0.4, DARK);
  p.loft(f.on([[0.2, 0.42], [0.52, 0.42], [0.5, 0.92, 0.9], [0.23, 0.92, 0.9]]), -W * 0.56, W * 0.56, GLASS); // the cab
  p.box(f.X(0.19), f.X(0.54), f.Y(0.92), f.Y(0.98), -W * 0.6, W * 0.6, color);
  p.box(f.X(0.545), f.X(0.565), f.Y(0.55), f.Y(0.9), W * 0.2, W * 0.26, DARK); // the exhaust
  p.box(f.X(0.96), f.X(0.985), f.Y(0.42), f.Y(0.49), -W * 0.3, W * 0.3, LAMP);
  for (const s of [-1, 1])
    for (const [u, r, w] of [[0.24, 0.98, 0.5], [0.83, 0.7, 0.42]]) {
      const z = [s * W, s * (W - w)].sort((a, b) => a - b);
      p.wheel(f.X(u), r, ...z, r, DARK, 14);
      p.wheel(f.X(u), r, z[0] - 0.01, z[1] + 0.01, r * 0.55, WHITE, 14);
      p.box(f.X(u) - r * 0.75, f.X(u) + r * 0.75, 2 * r + 0.02, 2 * r + 0.08, ...z, color); // its mudguard
    }
  return p;
}

// --- people: an i, its stem and its dot, in the spectators' colour on the map (rally_kinds.js RALLY_CATEGORIES) ---
function person(box) {
  const h = box[3],
    color = 0xfbc02d;
  return new Parts().box(-0.11, 0.11, 0, h * 0.76, -0.11, 0.11, color).box(-0.11, 0.11, h * 0.86, h, -0.11, 0.11, color);
}

// --- signs: the face a picture (drawn once), the rest grey ---
const svg = (w, h, art) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w * 2}" height="${h * 2}" viewBox="0 0 ${w} ${h}" font-family="Arial, sans-serif" font-weight="700">${art}</svg>`;
const round = (fill, art) => svg(100, 100, `<path d="M0 0h100v100H0z" fill="#eef0f1"/><circle cx="50" cy="50" r="41" fill="${fill}" stroke="#333" stroke-width="5"/>${art}`);
const Y_ = "#e2de3c",
  R_ = "#f0474b",
  B_ = "#4f9ce0";
const FLAG = '<path d="M62 24l6 52" stroke="#333" stroke-width="3"/>';
const CHEQUER =
  FLAG +
  '<path d="M24 34q16 8 36-6l5 32q-18 12-34 4z" fill="#fff" stroke="#333" stroke-width="2"/>' +
  [[26, 37], [44, 35], [36, 45], [54, 41], [30, 55], [47, 54]].map(([x, y]) => `<path d="M${x} ${y}h9l2 9h-9z" fill="#333"/>`).join("");
const CLOCK = '<circle cx="50" cy="50" r="25" fill="none" stroke="#333" stroke-width="4"/><path d="M37 34L50 52L64 44" fill="none" stroke="#333" stroke-width="4"/>';
const BOLT = '<path d="M56 20L36 54h13L42 82L66 44H53z" fill="#222"/>';
const CROSS = '<path d="M42 26h16v16h16v16H58v16H42V58H26V42h16z" fill="#222"/>';
const tall = (fill, art) => svg(100, 133, `<path d="M0 0h100v133H0z" fill="${fill}"/><g transform="translate(0 16)">${art}</g>`);
const stripes = (n) => svg(20, 110, '<path d="M0 0h20v110H0z" fill="#e6eaeb"/>' + Array.from({ length: n }, (_, i) => `<path d="M2 ${30 + i * 13}L16 ${13 + i * 13}h3L5 ${30 + i * 13}z" fill="#c62828"/>`).join(""));
const chevrons = (left) => {
  const one = (x) => `<path d="${left ? `M${x + 16} 4L${x} 33L${x + 16} 62h12L${x + 12} 33L${x + 28} 4z` : `M${x + 12} 4L${x + 28} 33L${x + 12} 62H${x}L${x + 16} 33L${x} 4z`}" fill="#d32f2f"/>`;
  return svg(96, 66, '<path d="M0 0h96v66H0z" fill="#f2f2f2"/>' + [2, 34, 66].map(one).join(""));
};
const number = (n, w, h, ground, ink) => svg(w, h, `<path d="M0 0h${w}v${h}H0z" fill="${ground}"/><text x="${w / 2}" y="${h / 2}" dy=".36em" text-anchor="middle" font-size="${n.length > 2 ? w * 0.48 : w * 0.6}" fill="${ink}">${n}</text>`);
const NO_PUBLIC = svg(
  60, 100,
  '<path d="M0 0h60v100H0z" fill="#e5353a"/><circle cx="30" cy="32" r="21" fill="#fff" stroke="#333" stroke-width="2"/><path d="M16 27h5v14h-5zM24 25h5v16h-5zM32 25h5v16h-5zM40 27h5v14h-5z" fill="#222"/><path d="M15 17L45 47" stroke="#e5353a" stroke-width="4"/><text x="30" y="71" text-anchor="middle" font-size="9.5" fill="#222">NO PUBLIC</text><path d="M15 80h30v11H15z" fill="#fff"/>'
);
const FACES = {
  start: round(R_, FLAG + '<path d="M26 36q16 8 34-8l5 32q-18 12-33 6z" fill="#333"/>'),
  time_control: round(Y_, CLOCK),
  zone_end: round("#f6a84b", '<path d="M14 68L66 16M22 76L76 22M31 83L84 31" stroke="#333" stroke-width="5"/>'),
  finish_warning: round(Y_, CHEQUER),
  finish: round(R_, CHEQUER),
  stop: round(R_, '<text x="50" y="59" text-anchor="middle" font-size="25" fill="#333">STOP</text>'),
  radio_warning: tall(Y_, BOLT),
  radio_point: tall(B_, BOLT),
  medical_warning: tall(Y_, CROSS),
  medical_point: tall(B_, CROSS),
  stop_3: stripes(3),
  stop_2: stripes(2),
  stop_1: stripes(1),
  no_public: NO_PUBLIC,
  chevron_left: chevrons(true),
  chevron_right: chevrons(false),
  bale_left: chevrons(true),
  bale_right: chevrons(false),
};
const drawn = new Map(); // a picture -> its texture: one for every sign of a kind, and for every tape
function picture(art) {
  if (!drawn.has(art)) {
    const p = drawPicture(art);
    drawn.set(art, p);
    p.catch(() => drawn.delete(art));
  }
  return drawn.get(art);
}
async function drawPicture(art) {
  const img = new Image();
  img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(art)}`;
  await img.decode();
  const c = document.createElement("canvas");
  c.width = img.naturalWidth;
  c.height = img.naturalHeight;
  c.getContext("2d").drawImage(img, 0, 0);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.wrapS = THREE.RepeatWrapping; // the tape's
  return tex;
}
// a picture's surface: quads [a, b, c, d] from its lower left corner round, each showing the u from u0 to u1 of it
function surface(quads) {
  const pos = [],
    uv = [];
  for (const [a, b, c, d, u0 = 0, u1 = 1] of quads) {
    pos.push(...a, ...b, ...c, ...a, ...c, ...d);
    uv.push(u0, 0, u1, 0, u1, 1, u0, 0, u1, 1, u0, 1);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.computeVertexNormals();
  return g;
}
// a board from y0 to y1, its top z back by lean, the picture on its front (and its back, both)
function board(p, half, y0, y1, color, { z = 0.012, lean = 0, both = false } = {}) {
  p.quad([-half, y0, -z], [half, y0, -z], [half, y1, -z - lean], [-half, y1, -z - lean], color);
  for (const s of [-half, half]) p.quad([s, y0, -z], [s, y0, z], [s, y1, z - lean], [s, y1, -z - lean], color);
  p.quad([-half, y1, z - lean], [half, y1, z - lean], [half, y1, -z - lean], [-half, y1, -z - lean], color);
  const k = z + 0.002;
  const front = [[-half, y0, k], [half, y0, k], [half, y1, k - lean], [-half, y1, k - lean]];
  const back = [[half, y0, -k], [-half, y0, -k], [-half, y1, -k - lean], [half, y1, -k - lean]];
  return surface(both ? [front, back] : [front]);
}
function sign(kind, box) {
  const p = new Parts(),
    [, half, y0, top] = box;
  if (kind.startsWith("stop_")) {
    p.box(-0.02, 0.02, y0, top, -0.03, -0.01, METAL);
    return [p, board(p, 0.1, top - 1.12, top - 0.03, METAL)];
  }
  if (kind === "no_public") {
    p.box(-0.02, 0.02, y0, top, -0.035, -0.015, METAL);
    return [p, board(p, 0.3, top - 0.95, top, METAL)];
  }
  if (kind.startsWith("chevron_")) {
    for (const s of [-1, 1]) p.box(s * half * 0.6 - 0.015, s * half * 0.6 + 0.015, y0, top, -0.04, -0.015, METAL);
    return [p, board(p, half, top - 0.42, top, METAL)];
  }
  // on the ground, leaning on its frame
  const lean = 0.12;
  for (const s of [-1, 1]) p.quad([s * half * 0.8 - 0.015, 0, -0.26], [s * half * 0.8 + 0.015, 0, -0.26], [s * half * 0.8 + 0.015, top * 0.85, -0.13], [s * half * 0.8 - 0.015, top * 0.85, -0.13], METAL);
  return [p, board(p, half, 0, top, 0x8d9196, { lean })];
}
function numbered(kind, [, n, color], box, foot) {
  const p = new Parts(),
    top = box[3];
  const distance = kind === "distance_sign",
    half = distance ? 0.24 : 0.175,
    h = distance ? 0.34 : 0.36;
  p.box(-0.02, 0.02, -0.15, top - 0.05, -0.02, -0.004, WOOD);
  if (foot) p.post(0, 0, 0, 0.09, 0.17, 0.12, DARK);
  const red = distance && n === "50" && color === "white";
  const art = number(n, 100, Math.round((100 * h) / (2 * half)), red ? "#ee3b3b" : color === "yellow" ? "#f2c530" : "#f4f5f5", red ? "#fff" : "#2b2b2b");
  return [p, board(p, half, top - h, top, METAL, { z: 0.006, both: true }), art];
}
// the chicane's bale: standing, its chevrons twice round it
function bale(box) {
  const r = box[1],
    top = box[3],
    n = 16;
  const at = (i, y, k = r) => [k * Math.sin((2 * Math.PI * i) / n), y, k * Math.cos((2 * Math.PI * i) / n)];
  const p = new Parts().post(0, 0, 0, top, r * 0.97, r * 0.97, WHITE, n);
  const u = (i) => ((i + 4) / 8) % 1; // the picture's middle to the front
  const band = [];
  for (let i = 0; i < n; i++) band.push([at(i, top * 0.12), at(i + 1, top * 0.12), at(i + 1, top * 0.92), at(i, top * 0.92), u(i), u(i) + 1 / 8]);
  return [p, surface(band)];
}

function plain(name, box) {
  const [x0, x1, y0, y1, z0, z1] = box;
  const p = new Parts();
  if (name === "plastic_barrier") return p.loft([[z0, y0], [z1, y0], [z1 * 0.9, y0 + 0.28 * y1], [z1 * 0.35, y0 + 0.62 * y1], [z1 * 0.35, y1], [z0 * 0.35, y1], [z0 * 0.35, y0 + 0.62 * y1], [z0 * 0.9, y0 + 0.28 * y1]], x0, x1, 0xe4e8ea); // along z: turned below
  // the bales: the wrapped one dark with a lighter face, the straw one with its rings; lying along z or standing on end
  if (name === "hay_bale") return p.wheel(0, y1 / 2, z0, z1, y1 / 2, 0x3d4043, 20).wheel(0, y1 / 2, z0 - 0.01, z1 + 0.01, y1 * 0.4, 0x5c6165, 20);
  if (name === "straw_bale") return p.wheel(0, y1 / 2, z0, z1, y1 / 2, 0xd4a94a, 20).wheel(0, y1 / 2, z0 - 0.01, z1 + 0.01, y1 * 0.36, 0xb98d35, 20).wheel(0, y1 / 2, z0 - 0.02, z1 + 0.02, y1 * 0.16, 0x9c7428, 16);
  if (name === "hay_bale_standing") return p.post(0, 0, 0, y1, x1, x1, 0x3d4043, 20).post(0, 0, y1, y1 + 0.01, x1 * 0.8, x1 * 0.8, 0x5c6165, 20);
  if (name === "straw_bale_standing") return p.post(0, 0, 0, y1, x1, x1, 0xd4a94a, 20).post(0, 0, y1, y1 + 0.01, x1 * 0.72, x1 * 0.72, 0xb98d35, 20).post(0, 0, y1 + 0.01, y1 + 0.02, x1 * 0.32, x1 * 0.32, 0x9c7428, 16);
  if (name === "canopy_tent") {
    // its legs at the corners, the valance round the top and the roof up to its peak (the game's 3 m tent, as big as
    // its box: rally_objects.py TENT_SCALE)
    const k = x1 / 1.6, e = x1 - 0.06 * k, low = 2.33 * k, eave = 2.6 * k;
    for (const [x, z] of [[-e, -e], [e, -e], [e, e], [-e, e]]) p.post(x, z, 0, low, 0.045 * k, 0.045 * k, METAL, 6);
    p.box(x0, x1, low, eave, z0, z0 + 0.02, WHITE).box(x0, x1, low, eave, z1 - 0.02, z1, WHITE).box(x0, x0 + 0.02, low, eave, z0, z1, WHITE).box(x1 - 0.02, x1, low, eave, z0, z1, WHITE);
    const top = [0, y1, 0], c = [[x0, eave, z0], [x1, eave, z0], [x1, eave, z1], [x0, eave, z1]];
    for (let k = 0; k < 4; k++) p.tri(c[k], c[(k + 1) % 4], top, k % 2 ? 0xe6e8ea : WHITE);
    return p;
  }
  if (name === "cone") return p.box(-0.17, 0.17, 0, 0.04, -0.17, 0.17, DARK).post(0, 0, 0.04, 0.3, 0.12, 0.085, PAINT.orange).post(0, 0, 0.3, 0.46, 0.085, 0.06, WHITE).post(0, 0, 0.46, y1, 0.06, 0.02, PAINT.orange);
  if (name === "corner_cut") return p.box(-0.14, 0.14, 0, 0.5, -0.14, 0.14, RED).box(-0.11, 0.11, 0.5, 0.51, -0.11, 0.11, METAL).post(0, 0, 0.5, y1, 0.03, 0.03, RED, 6).post(0, 0, y1 - 0.2, y1 - 0.12, 0.032, 0.032, WHITE, 6);
  // the floodlights: the trailer with its feet, its mast and its lamps, the lattice mast on its cross of beams
  if (name === "floodlight_trailer") {
    p.box(-0.65, 0.65, 0.45, 1.6, -1.1, 0.5, PAINT.yellow).box(-0.05, 0.05, 0.45, 0.55, z0, -1.1, DARK);
    for (const s of [-1, 1]) p.box(s * 0.72 - 0.1, s * 0.72 + 0.1, 0, 0.8, -0.75, 0.05, DARK).box(s * 1.5 - 0.1, s * 1.5 + 0.1, 0, 0.6, -1.35, -1.15, METAL);
    p.box(-1.5, 1.5, 0.45, 0.55, -1.3, -1.2, METAL).post(0, -0.8, 1.6, 7.35, 0.09, 0.05, METAL);
    return p.box(-0.6, 0.6, 7.35, y1, -1.4, -0.1, LAMP);
  }
  if (name === "floodlight_mast") {
    p.box(x0, x1, 0.25, 0.65, -0.2, 0.2, METAL).box(-0.2, 0.2, 0.25, 0.65, z0, z1, METAL);
    for (const [x, z] of [[x0 + 0.1, 0], [x1 - 0.1, 0], [0, z0 + 0.1], [0, z1 - 0.1]]) p.post(x, z, 0, 0.8, 0.08, 0.05, DARK, 6);
    for (const [x, z] of [[-0.2, -0.2], [0.2, -0.2], [0.2, 0.2], [-0.2, 0.2]]) p.post(x, z, 0.65, 7.9, 0.03, 0.03, METAL, 5);
    for (let y = 1.1; y < 7.9; y += 0.55) p.box(-0.2, 0.2, y, y + 0.04, -0.2, 0.2, METAL);
    return p.box(-1.3, 1.3, 7.7, 7.8, -0.05, 0.05, METAL).box(-1.2, 1.2, 7.9, y1, -0.6, 0.6, LAMP);
  }
  // the fireworks: three tubes, where they go up from (the game has nothing there)
  if (name.startsWith("fireworks_")) {
    for (const [i, x] of [-0.18, 0, 0.18].entries()) p.post(x, 0, 0, y1, 0.08, 0.08, [0xec407a, 0xffca28, 0x66bb6a][i], 10);
    return p;
  }
  if (name === "stake") return p.box(x0 * 0.7, x1 * 0.7, y0 - 0.2, y1, z0 * 0.7, z1 * 0.7, WOOD);
  // the barbed wire's branches and posts (barbed_branch_110 ...; its wires, barbed_<i>, are the Stage IR's own mesh)
  if (/^barbed_(branch_\d+|post)$/.test(name)) return p.box(x0 * 0.7, x1 * 0.7, y0, y1, z0 * 0.7, z1 * 0.7, WOOD);
  if (name === "arrow_pole") return p.box(x0, x1, y0, y1, z0, z1, 0x7a6d60);
  if (name === "pole") {
    p.box(-0.18, 0.18, 0, 0.06, -0.15, 0.15, DARK);
    for (let i = 0; i < 9; i++) p.post(0, 0, 0.06 + i * 0.1075, 0.06 + (i + 1) * 0.1075, 0.03, 0.03, i % 2 ? WHITE : RED, 6);
    return p;
  }
  if (name.startsWith("ambulance_") && name.endsWith("_lights") || name === "ambulance_lights") return p.box(0.25, 0.75, y0 + 0.02, y1 + 0.03, -0.62, 0.62, WHITE).box(0.4, 0.78, y0 + 0.04, y1 + 0.05, -0.64, -0.3, BEACON).box(0.4, 0.78, y0 + 0.04, y1 + 0.05, 0.3, 0.64, BEACON).box(-2.95, -2.7, y0 - 0.05, y1, -0.85, 0.85, BEACON);
  return null;
}
function arrow(way, color, [x0, x1, y0, y1]) {
  // a long triangle, its point the way to go, edged in grey
  const mid = (y0 + y1) / 2,
    xm = (x0 + x1) / 2;
  const tri = { left: [[x0, mid], [x1, y0], [x1, y1]], right: [[x1, mid], [x0, y1], [x0, y0]], straight: [[xm, y1], [x0, y0], [x1, y0]] }[way];
  const c = [0, 1].map((k) => (tri[0][k] + tri[1][k] + tri[2][k]) / 3);
  const p = new Parts().loft(tri, 0, 0.012, METAL);
  return p.loft(tri.map(([x, y]) => [c[0] + (x - c[0]) * 0.78, c[1] + (y - c[1]) * 0.78]), -0.002, 0.016, PAINT[color]);
}

function vehicle(name, box) {
  if (name === "ambulance") return ambulance(box, "france"); // a Stage IR from before the liveries
  let m = name.match(/^ambulance_(\w+)$/);
  if (m) return ambulance(box, m[1]);
  if (name === "intervention_car") return car(box, "suv", 0xc62f35);
  if (name === "service_car") {
    const p = car(box, "suv", 0xa8232a, WHITE),
      f = frame(box);
    for (const s of [-1, 1]) p.quad(...[[0.03, 0.47], [0.93, 0.44], [0.93, 0.53], [0.03, 0.58]].map(([u, v]) => [f.X(u), f.Y(v), s * (f.half + 0.012)]), 0xf39a2b);
    return p.box(f.X(0.42), f.X(0.48), f.Y(1), f.Y(1) + 0.09, -f.half * 0.6, f.half * 0.6, RED);
  }
  m = name.match(/^(parked_car|crew_van|recovery_tractor)_([a-z]+)_([a-z]+)$/);
  if (!m) return null;
  const color = PAINT[m[3]];
  if (m[2] === "motorhome") return motorhome(box, color);
  if (m[2] === "tractor") return tractor(box, color);
  if (m[1] === "crew_van") return van(box, color, m[2] === "passenger" && [[0.05, 0.3], [0.33, 0.6]]);
  return CARS[m[2]] ? car(box, m[2], color) : null;
}

// what is to be read by its colour: a little of it in the shade too
const lit = ({ color, map = null }) => new THREE.MeshLambertMaterial({ color: color ?? 0xffffff, map, emissive: color ?? 0xffffff, emissiveMap: map, emissiveIntensity: 0.35, side: THREE.DoubleSide });

// --- the tape: the Stage IR's own ribbon, red and white (the game's stripes, 0.4 m a pair) or in its colour ---
const TAPE_REPEAT = 0.4; // m, rally_objects.py
async function tape(node) {
  const color = { rally_tape_red: 0xc4161c, rally_tape_green: 0x2c6e2c }[node.material?.name];
  if (color !== undefined) return [{ geometry: node.geometry, material: lit({ color }) }];
  const map = await picture(svg(64, 16, '<path d="M0 0h64v16H0z" fill="#e8e8e4"/><path d="M0 16L12 0H44L32 16z" fill="#c4161c"/>'));
  return [{ geometry: along(node, TAPE_REPEAT), material: lit({ map }) }];
}

// --- the safety netting: the Stage IR's own band, 0.8 m high, orange cords in a diamond mesh (0.5 m a repeat) ---
const NET_REPEAT = 0.5; // m, rally_objects.py
async function net(node) {
  // the cords white on black: what is seen of it (alphaMap), all of it orange
  const cords = Array.from({ length: 5 }, (_, i) => `M${i * 16 - 32} 64l32-64M${i * 16} 64l-32-64`).join("");
  const alphaMap = await picture(svg(40, 64, `<path d="M0 0h40v64H0z"/><path d="${cords}" stroke="#fff" stroke-width="3.2" fill="none"/><path d="M0 1.5h40M0 62.5h40" stroke="#fff" stroke-width="3"/>`));
  return [{ geometry: along(node, NET_REPEAT), material: Object.assign(lit({ color: 0xe85c10 }), { alphaMap, alphaTest: 0.3 }) }];
}

// a band's geometry with its picture along it, `repeat` m a time
function along(node, repeat) {
  // how far along each corner is: its quads (start, end, end lower, start lower) one after the other, each twice
  const p = node.geometry.getAttribute("position"),
    uv = new Float32Array(p.count * 2);
  const key = (i) => `${p.getX(i).toFixed(3)},${p.getY(i).toFixed(3)},${p.getZ(i).toFixed(3)}`;
  const far = new Map();
  for (let i = 0; i + 3 < p.count; i += 4) {
    const a = far.get(key(i)) ?? 0;
    const b = a + Math.hypot(p.getX(i + 1) - p.getX(i), p.getY(i + 1) - p.getY(i), p.getZ(i + 1) - p.getZ(i));
    if (!far.has(key(i + 1))) far.set(key(i + 1), b);
    uv.set([a, 1, b, 1, b, 0, a, 0].map((v, k) => (k % 2 ? v : v / repeat)), i * 2);
  }
  const geometry = node.geometry.clone();
  geometry.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  return geometry;
}

const solid = (p) => ({ geometry: p.geometry(), material: new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide }) });
const faced = async (geometry, art) => ({ geometry, material: lit({ map: await picture(art) }) });
// the shape of a piece, [{geometry, material}]: name its template's without acrmg_rally_, node the Stage IR's mesh of
// it (its box says the size); null: no shape of its own
export async function rallyShape(name, node) {
  if (/^tape_\d+$/.test(name)) return tape(node);
  if (/^net_\d+$/.test(name)) return net(node);
  node.geometry.computeBoundingBox();
  const { min, max } = node.geometry.boundingBox;
  const box = [min.x, max.x, min.y, max.y, min.z, max.z];
  if (name.startsWith("person_")) return [solid(person(box))];
  const lights = /^ambulance(_\w+)?_lights$/.test(name);
  const car_ = lights ? null : vehicle(name, box);
  if (car_) return [solid(car_)];
  const m = name.match(/^(junction_arrow|distance_sign|jump_measure)_([a-z0-9]+)_([a-z]+?)(_foot)?$/);
  if (m && m[1] === "junction_arrow") return [solid(arrow(m[2], m[3], box))];
  if (m) {
    const [p, face, art] = numbered(m[1], [m[1], m[2], m[3]], box, !!m[4]);
    return [solid(p), await faced(face, art)];
  }
  if (FACES[name]) {
    const [p, face] = name.startsWith("bale_") ? bale(box) : sign(name, box);
    return [solid(p), await faced(face, FACES[name])];
  }
  const p = plain(name, box);
  if (!p) return null;
  const s = solid(p);
  if (name === "plastic_barrier") s.geometry.rotateY(Math.PI / 2); // its outline is across it
  return [s];
}
