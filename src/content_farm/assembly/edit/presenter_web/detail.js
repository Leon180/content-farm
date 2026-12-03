// Fabric feel and lash weight, added at load time: procedural tiling normal maps per garment, and a
// thickened eyeline/eyelash texture. Patterns are generated, deterministic, and need no assets.
import * as THREE from "three";

const SIZE = 256;

function hash(x, y) {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return s - Math.floor(s);
}

// Smooth value noise on a `cells`-periodic lattice, so the tile wraps seamlessly.
function noise(x, y, cells) {
  const fx = (x / SIZE) * cells, fy = (y / SIZE) * cells;
  const ix = Math.floor(fx), iy = Math.floor(fy);
  const tx = fx - ix, ty = fy - iy;
  const sx = tx * tx * (3 - 2 * tx), sy = ty * ty * (3 - 2 * ty);
  const h = (i, j) => hash(((ix + i) % cells + cells) % cells, ((iy + j) % cells + cells) % cells);
  const top = h(0, 0) + (h(1, 0) - h(0, 0)) * sx;
  const bottom = h(0, 1) + (h(1, 1) - h(0, 1)) * sx;
  return top + (bottom - top) * sy;
}

const TAU = Math.PI * 2;
const HEIGHT = {
  rib: (x, y) => 0.7 * Math.abs(Math.sin((x / SIZE) * TAU * 16)) + 0.3 * noise(x, y, 32),
  fleece: (x, y) => 0.6 * noise(x, y, 24) + 0.4 * noise(x, y, 64),
  twill: (x, y) => 0.75 * (0.5 + 0.5 * Math.sin(((x + y) / SIZE) * TAU * 12)) + 0.25 * noise(x, y, 48),
};

function normalMap(kind, strength) {
  const height = HEIGHT[kind];
  const data = new Uint8Array(SIZE * SIZE * 4);
  const h = (x, y) => height((x + SIZE) % SIZE, (y + SIZE) % SIZE);
  for (let y = 0; y < SIZE; y++) {
    for (let x = 0; x < SIZE; x++) {
      const dx = (h(x + 1, y) - h(x - 1, y)) * strength;
      const dy = (h(x, y + 1) - h(x, y - 1)) * strength;
      const len = Math.hypot(dx, dy, 1);
      const i = (y * SIZE + x) * 4;
      data[i] = 128 + (127 * -dx) / len;
      data[i + 1] = 128 + (127 * -dy) / len;
      data[i + 2] = 255 / len;
      data[i + 3] = 255;
    }
  }
  const tex = new THREE.DataTexture(data, SIZE, SIZE, THREE.RGBAFormat);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.generateMipmaps = true;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.needsUpdate = true;
  return tex;
}

// Material-name pattern -> fabric. Repeat counts are per UV unit (VRoid atlases span 0..1).
const FABRICS = [
  { match: /CLOTH_01/, kind: "rib", repeat: [36, 36], strength: 1.2, scale: 0.45 },
  { match: /Bottoms/, kind: "fleece", repeat: [28, 28], strength: 2.0, scale: 0.5 },
  { match: /^Plaid/, kind: "twill", repeat: [6, 3], strength: 1.4, scale: 0.6 },
];

const cache = {};

export function addFabric(material) {
  const fabric = FABRICS.find((f) => f.match.test(material.name));
  if (!fabric || material.isOutline) return;
  const key = `${fabric.kind}:${fabric.repeat}`;
  if (!cache[key]) {
    cache[key] = normalMap(fabric.kind, fabric.strength);
    cache[key].repeat.set(...fabric.repeat);
  }
  material.normalMap = cache[key];
  material.normalScale = new THREE.Vector2(fabric.scale, fabric.scale);
  material.needsUpdate = true;
}

// Thicken and deepen the lash/eyeline strokes: stamp the texture a few px around itself, then darken.
export function boldLashes(material) {
  if (!/FaceEyeline/.test(material.name) || !material.map || !material.map.image) return;
  const source = material.map.image;
  const canvas = document.createElement("canvas");
  canvas.width = source.width;
  canvas.height = source.height;
  const ctx = canvas.getContext("2d");
  const r = Math.max(2, Math.round(source.width / 1024) * 4);
  for (const [dx, dy] of [[0, 0], [-r, 0], [r, 0], [0, r], [-r, r * 0.6], [r, r * 0.6]]) ctx.drawImage(source, dx, dy);
  ctx.globalCompositeOperation = "source-atop";
  ctx.fillStyle = "rgba(20, 10, 18, 0.7)";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const tex = material.map.clone();
  tex.image = canvas;
  tex.needsUpdate = true;
  material.map = tex;
}
