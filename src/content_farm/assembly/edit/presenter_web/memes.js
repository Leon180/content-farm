// Meme expressions: mixes of the standard VRM expressions plus small manga symbols
// (sweat drop, anger mark, sparkles, tears, gloom lines, "?", blush) drawn procedurally on canvases.
import * as THREE from "three";
import { DRAW, MEME_SYMBOLS } from "./symbols.js";

// expr: VRM expression weights; mouth: scale for the voice-driven mouth; look: eye pitch/yaw (deg);
// symbols per meme live in symbols.js (MEME_SYMBOLS).
export const MEMES = {
  smug: { expr: { relaxed: 0.85, happy: 0.25 }, mouth: 0.6, look: { pitch: 0, yaw: 14 } },
  serious: { expr: { angry: 0.9, blink: 0.38 }, mouth: 0.5, look: { pitch: 4, yaw: 0 } },
  shock: { expr: { surprised: 1, aa: 0.7 }, mouth: 0.3, look: null },
  dead_eye: { expr: { blink: 0.5, neutral: 1 }, mouth: 0.5, look: { pitch: -3, yaw: 0 } },
  wink: { expr: { blinkLeft: 1, happy: 0.55 }, mouth: 0.8, look: null },
  cry: { expr: { sad: 1 }, mouth: 0.6, look: { pitch: -4, yaw: 0 } },
  pout: { expr: { angry: 0.8, ou: 0.55 }, mouth: 0.35, look: null },
  sparkle: { expr: { happy: 1 }, mouth: 0.8, look: null },
  confused: { expr: { ih: 0.35, sad: 0.2 }, mouth: 0.6, look: { pitch: 14, yaw: -10 } },
};

function canvasTexture(draw) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 256;
  const ctx = canvas.getContext("2d");
  ctx.lineCap = ctx.lineJoin = "round";
  draw(ctx);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// Placement in the head bone's frame (metres; +X = character's left = viewer's right, +Z = forward).
const PLACE = {
  sweat: { pos: [0.115, 0.15, 0.06], size: 0.07 },
  anger: { pos: [-0.1, 0.19, 0.09], size: 0.095 },
  sparkle: { pos: [0.15, 0.17, 0.05], size: 0.12 },
  tears: { pos: [0, 0.0, 0.11], size: 0.115 },
  gloom: { pos: [0, 0.115, 0.13], size: 0.15 },
  question: { pos: [0.16, 0.22, 0.02], size: 0.09 },
  blush: { pos: [0, 0.045, 0.105], size: 0.13 },
};

export class MemeSymbols {
  constructor(scene) {
    this.group = new THREE.Group();
    scene.add(this.group);
    this.sprites = {};
    for (const [name, draw] of Object.entries(DRAW)) {
      const material = new THREE.SpriteMaterial({ map: canvasTexture(draw), transparent: true, depthTest: false });
      const sprite = new THREE.Sprite(material);
      sprite.position.set(...PLACE[name].pos);
      sprite.scale.setScalar(PLACE[name].size);
      sprite.renderOrder = 10;
      sprite.visible = false;
      this.group.add(sprite);
      this.sprites[name] = sprite;
    }
  }

  // Follow the head; show the symbols of `meme` at `weight` with a little life (bob / twinkle).
  update(headNode, meme, weight, t) {
    headNode.getWorldPosition(this.group.position);
    headNode.getWorldQuaternion(this.group.quaternion);
    const active = new Set(meme && MEME_SYMBOLS[meme] ? MEME_SYMBOLS[meme] : []);
    for (const [name, sprite] of Object.entries(this.sprites)) {
      sprite.visible = active.has(name) && weight > 0.01;
      if (!sprite.visible) continue;
      const base = PLACE[name];
      const pulse = name === "sparkle" ? 1 + 0.15 * Math.sin(t * 9) : name === "anger" ? 1 + 0.12 * Math.abs(Math.sin(t * 6)) : 1;
      sprite.scale.setScalar(base.size * pulse * (0.6 + 0.4 * weight));
      sprite.position.set(base.pos[0], base.pos[1] - (name === "sweat" ? 0.01 * ((t * 1.5) % 1) : 0), base.pos[2]);
      sprite.material.opacity = weight;
    }
  }
}
