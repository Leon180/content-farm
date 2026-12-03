// Live2D presenter page: a Cubism model on a transparent square canvas, posed per frame by the driver.
// Query: ?model=model/<name>.model3.json&size=<px>&framing=upper|full&side=right|left[&anchor=<drawable id>]
// window.paramIds: the model's parameter IDs (the driver only sends those).
// window.renderFrame({t, params, meme, memeWeight}) applies the parameters, steps physics by a fixed
// dt and returns a PNG data URL. window.ready / window.loadError signal load state.
import { CubismFramework, LogLevel, Option } from "@framework/live2dcubismframework";
import { CubismModelSettingJson } from "@framework/cubismmodelsettingjson";
import { CubismUserModel } from "@framework/model/cubismusermodel";
import { CubismMatrix44 } from "@framework/math/cubismmatrix44";
import { CubismIdHandle } from "@framework/id/cubismid";
import { CubismShaderManager_WebGL } from "@framework/rendering/cubismshader_webgl";
import { DRAW, MEME_SYMBOLS } from "./symbols.js";

declare global {
  interface Window {
    ready?: boolean;
    loadError?: string;
    paramIds?: string[];
    renderFrame?: (a: FrameArgs) => string;
  }
}

interface FrameArgs { t: number; params: Record<string, number>; meme: string | null; memeWeight: number }
interface Box { minX: number; minY: number; maxX: number; maxY: number }

const query = new URLSearchParams(location.search);
const SIZE = Number(query.get("size") || 720);
const FRAMING = query.get("framing") === "full" ? "full" : "upper";
const MODEL_PATH = query.get("model") || "";
const ANCHOR = query.get("anchor") || "";
const FILL = 0.92;          // share of canvas height the framed span fills
const UPPER_SHARE = 0.42;   // upper framing: top of the head down to this share of the model height
const SHADER_PATH = "./shaders/";  // the framework fetches its blend shaders from here
const DRAWN_SYMBOLS: Record<string, string> = { sweat: "ParamSweat", tears: "ParamTears", gloom: "ParamGloom" };

const glCanvas = document.createElement("canvas");
glCanvas.width = glCanvas.height = SIZE;
const gl = glCanvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true })!;
const out = document.createElement("canvas");
out.width = out.height = SIZE;
document.body.appendChild(out);
const ctx = out.getContext("2d")!;

async function fetchBuffer(path: string): Promise<ArrayBuffer> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.arrayBuffer();
}

function loadImage(path: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`texture failed: ${path}`));
    img.src = path;
  });
}

function uploadTexture(img: HTMLImageElement): WebGLTexture {
  const tex = gl.createTexture()!;
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 1);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
  gl.generateMipmap(gl.TEXTURE_2D);
  return tex;
}

class Presenter extends CubismUserModel {
  setting!: CubismModelSettingJson;
  ids: string[] = [];
  private handles = new Map<string, CubismIdHandle>();

  async load(path: string): Promise<void> {
    const base = path.slice(0, path.lastIndexOf("/") + 1);
    const json = await fetchBuffer(path);
    this.setting = new CubismModelSettingJson(json, json.byteLength);
    this.loadModel(await fetchBuffer(base + this.setting.getModelFileName()));
    const physics = this.setting.getPhysicsFileName();
    if (physics) {
      const buf = await fetchBuffer(base + physics);
      this.loadPhysics(buf, buf.byteLength);
    }
    const pose = this.setting.getPoseFileName();
    if (pose) {
      const buf = await fetchBuffer(base + pose);
      this.loadPose(buf, buf.byteLength);
    }
    this.createRenderer(SIZE, SIZE);
    this.getRenderer().startUp(gl);
    this.getRenderer().setIsPremultipliedAlpha(true);
    for (let i = 0; i < this.setting.getTextureCount(); i++) {
      const img = await loadImage(base + this.setting.getTextureFileName(i));
      this.getRenderer().bindTexture(i, uploadTexture(img));
    }
    const model = this.getModel();
    for (let i = 0; i < model.getParameterCount(); i++) this.ids.push(model.getParameterId(i).getString());
  }

  setParams(params: Record<string, number>): void {
    const model = this.getModel();
    for (const [id, value] of Object.entries(params)) {
      let handle = this.handles.get(id);
      if (!handle) {
        handle = CubismFramework.getIdManager().getId(id);
        this.handles.set(id, handle);
      }
      model.setParameterValueById(handle, value);
    }
  }

  step(dt: number): void {
    const model = this.getModel();
    if (this._physics) this._physics.evaluate(model, dt);
    if (this._pose) this._pose.updateParameters(model, dt);
    model.update();
  }

  // Bounding box (model units) of visible drawables, optionally only those whose id matches `match`.
  bounds(match?: RegExp): Box | null {
    const model = this.getModel();
    const box: Box = { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity };
    for (let d = 0; d < model.getDrawableCount(); d++) {
      if (model.getDrawableOpacity(d) < 0.05) continue;
      if (match && !match.test(model.getDrawableId(d).getString())) continue;
      const v = model.getDrawableVertices(d);
      for (let k = 0; k < v.length; k += 2) {
        box.minX = Math.min(box.minX, v[k]); box.maxX = Math.max(box.maxX, v[k]);
        box.minY = Math.min(box.minY, v[k + 1]); box.maxY = Math.max(box.maxY, v[k + 1]);
      }
    }
    return Number.isFinite(box.minX) ? box : null;
  }

  draw(mvp: CubismMatrix44): void {
    const renderer = this.getRenderer();
    renderer.setMvpMatrix(mvp);
    renderer.setRenderState(gl.getParameter(gl.FRAMEBUFFER_BINDING), [0, 0, SIZE, SIZE]);
    renderer.drawModel(SHADER_PATH);
  }
}

let presenter: Presenter;
let mvp: CubismMatrix44;
let toPixel: (x: number, y: number) => [number, number];
let face: Box | null = null;
let faceGuess: Box;
let faceMatch: RegExp | null = null;

// Fit the framed span (head top down to the waist, or the whole model) to FILL of the canvas height.
function frame(): void {
  const all = presenter.bounds()!;
  const height = all.maxY - all.minY;
  const top = all.maxY + height * 0.02;
  const bottom = FRAMING === "full" ? all.minY : all.maxY - height * UPPER_SHARE;
  const scale = (2 * FILL) / (top - bottom);
  const cx = (all.minX + all.maxX) / 2;
  const tx = -cx * scale;
  const ty = -FILL - bottom * scale;  // bottom edge of the span sits at -FILL in clip space
  mvp = new CubismMatrix44();
  mvp.setMatrix(new Float32Array([scale, 0, 0, 0, 0, scale, 0, 0, 0, 0, 1, 0, tx, ty, 0, 1]));
  toPixel = (x, y) => [((x * scale + tx + 1) / 2) * SIZE, ((1 - (y * scale + ty)) / 2) * SIZE];
  // Fallback face box when no drawable names the face: proportions of a head-to-waist span.
  const span = all.maxY - (all.maxY - height * UPPER_SHARE);
  faceGuess = { minX: cx - 0.17 * span, maxX: cx + 0.17 * span, minY: top - 0.55 * span, maxY: top - 0.18 * span };
}

// Which drawables locate the face: ?anchor=<id>, else a HitArea named Head/Face, else ids containing face/head.
function findFaceMatch(): RegExp | null {
  if (ANCHOR) return new RegExp(`^${ANCHOR}$`);
  const s = presenter.setting;
  for (let i = 0; i < s.getHitAreasCount(); i++) {
    if (/head|face/i.test(s.getHitAreaName(i))) return new RegExp(`^${s.getHitAreaId(i).getString()}$`);
  }
  const model = presenter.getModel();
  for (let d = 0; d < model.getDrawableCount(); d++) {
    if (/face|head/i.test(model.getDrawableId(d).getString())) return /face|head/i;
  }
  return null;
}

// Symbols that the model does not draw itself, placed relative to the face box (fractions of its size).
const PLACE: Record<string, [number, number, number]> = {
  sweat: [0.62, -0.35, 0.32], anger: [-0.55, -0.5, 0.4], sparkle: [0.75, -0.45, 0.5],
  tears: [0, 0.2, 0.6], gloom: [0, -0.55, 0.8], question: [0.85, -0.75, 0.4], blush: [0, 0.22, 0.75],
};
const symbolCanvases: Record<string, HTMLCanvasElement> = {};
for (const [name, draw] of Object.entries(DRAW)) {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d")!;
  g.lineCap = g.lineJoin = "round";
  (draw as (g: CanvasRenderingContext2D) => void)(g);
  symbolCanvases[name] = c;
}

function drawSymbols(meme: string | null, weight: number, t: number): void {
  if (!meme || weight < 0.01 || !face) return;
  const [x0, y0] = toPixel(face.minX, face.maxY);
  const [x1, y1] = toPixel(face.maxX, face.minY);
  const w = x1 - x0, h = y1 - y0, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  ctx.globalAlpha = weight;
  for (const name of (MEME_SYMBOLS as Record<string, string[]>)[meme] || []) {
    if (DRAWN_SYMBOLS[name] && presenter.ids.includes(DRAWN_SYMBOLS[name])) continue;
    const [fx, fy, fs] = PLACE[name];
    const pulse = name === "sparkle" ? 1 + 0.15 * Math.sin(t * 9) : name === "anger" ? 1 + 0.12 * Math.abs(Math.sin(t * 6)) : 1;
    const size = fs * w * pulse * (0.6 + 0.4 * weight);
    ctx.drawImage(symbolCanvases[name], cx + fx * w - size / 2, cy + fy * h - size / 2, size, size);
  }
  ctx.globalAlpha = 1;
}

let lastT = 0;
function renderFrame(a: FrameArgs): string {
  presenter.setParams(a.params);
  presenter.step(Math.max(0, Math.min(0.1, a.t - lastT)) || 1 / 30);
  lastT = a.t;
  gl.viewport(0, 0, SIZE, SIZE);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT);
  presenter.draw(mvp);
  ctx.clearRect(0, 0, SIZE, SIZE);
  ctx.drawImage(glCanvas, 0, 0);
  face = (faceMatch && presenter.bounds(faceMatch)) || faceGuess;
  drawSymbols(a.meme, a.memeWeight, a.t);
  return out.toDataURL("image/png");
}

// The framework compiles its shaders asynchronously on the first draw; frames before that are blank.
async function shadersLoaded(): Promise<void> {
  const shader = () => CubismShaderManager_WebGL.getInstance().getShader(gl);
  for (let i = 0; i < 200; i++) {
    presenter.draw(mvp);
    if (shader()._isShaderLoaded) return;
    await new Promise((resolve) => setTimeout(resolve, 25));
  }
  throw new Error("Cubism shaders did not load from " + SHADER_PATH);
}

async function main(): Promise<void> {
  const option = new Option();
  option.logFunction = (message: string) => console.log(message);
  option.loggingLevel = LogLevel.LogLevel_Warning;
  CubismFramework.startUp(option);
  CubismFramework.initialize();
  presenter = new Presenter();
  await presenter.load(MODEL_PATH);
  presenter.step(0);
  frame();
  faceMatch = findFaceMatch();
  await shadersLoaded();
  window.paramIds = presenter.ids;
  window.renderFrame = renderFrame;
  window.ready = true;
}

main().catch((err: unknown) => {
  window.loadError = String(err instanceof Error ? err.message : err);
});
