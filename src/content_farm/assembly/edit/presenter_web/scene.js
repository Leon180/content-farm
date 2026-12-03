// Presenter layer: a VRM character on a transparent square canvas, posed per frame by the driver.
// Query: ?size=<px>&framing=upper|full&side=right|left. The driver copies the model next to this file.
// window.renderFrame({t, mouth, vowel, blink, expr, exprWeight, action, actionWeight, actionPhase,
// meme, memeWeight}) renders one deterministic frame and returns a PNG data URL.
// window.ready / window.loadError signal load state.
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { applyLook, setupLights } from "./look.js";
import { applyPose } from "./gestures.js";
import { MEMES, MemeSymbols } from "./memes.js";

const query = new URLSearchParams(location.search);
const SIZE = Number(query.get("size") || 720);
const FRAMING = query.get("framing") === "full" ? "full" : "upper";
const SIDE = query.get("side") === "left" ? -1 : 1;
const VOWELS = ["aa", "ih", "ou", "ee", "oh"];
const IDLE_HAPPY = 0.15;
const HEADROOM = 0.04;  // metres above the hair top
const FILL = 0.92;      // share of canvas height the framed span fills

const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, preserveDrawingBuffer: true });
renderer.setSize(SIZE, SIZE);
renderer.setPixelRatio(1);
renderer.setClearColor(0x000000, 0);
renderer.outputColorSpace = THREE.SRGBColorSpace;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(24, 1, 0.1, 20);

let vrm = null;
let symbols = null;

// Frame from the model itself: hair top (bounding box) down to the hips (upper) or feet (full).
function frameCamera() {
  const box = new THREE.Box3().setFromObject(vrm.scene);
  const hips = vrm.humanoid.getNormalizedBoneNode("hips").getWorldPosition(new THREE.Vector3());
  const top = box.max.y + HEADROOM;
  const bottom = FRAMING === "full" ? Math.max(0, box.min.y) : hips.y - 0.05;
  const mid = (top + bottom) / 2;
  const distance = (top - bottom) / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) / FILL;
  camera.position.set(0, mid, distance);
  camera.lookAt(0, mid, 0);
  return new THREE.Vector3(0, mid, 0);
}

function setExpressions({ mouth, vowel, blink, expr, exprWeight, meme, memeWeight }) {
  const em = vrm.expressionManager;
  Object.keys(em.expressionMap).forEach((name) => em.setValue(name, 0));
  const preset = meme && MEMES[meme] ? MEMES[meme] : null;
  const m = preset ? memeWeight : 0;
  const reaction = exprWeight * (1 - m);
  // Smiling or surprised eyes already change the eyelids; damp the mouth so shapes don't fight.
  const mouthScale = (expr === "surprised" ? 1 - 0.6 * reaction : 1) * (preset ? 1 - (1 - preset.mouth) * m : 1);
  const add = (name, value) => {
    if (em.getExpression(name)) em.setValue(name, Math.min(1, em.getValue(name) + value));
  };
  add(VOWELS[vowel % VOWELS.length], Math.min(1, mouth) * mouthScale);
  const eyesBusy = (expr === "happy" ? reaction : 0) + (preset && "blink" in preset.expr ? m : 0);
  add("blink", blink * Math.max(0, 1 - eyesBusy));
  add("happy", IDLE_HAPPY * (1 - Math.max(exprWeight, m)));
  if (expr) add(expr, reaction);
  if (preset) Object.entries(preset.expr).forEach(([name, w]) => add(name, w * m));
  return preset && preset.look ? { pitch: preset.look.pitch * m, yaw: preset.look.yaw * m } : null;
}

function setLook(looks) {
  if (!vrm.lookAt) return;
  const sum = looks.filter(Boolean).reduce((a, l) => ({ pitch: a.pitch + l.pitch, yaw: a.yaw + l.yaw }), { pitch: 0, yaw: 0 });
  vrm.lookAt.pitch = sum.pitch;
  vrm.lookAt.yaw = sum.yaw;
}

window.renderFrame = (args) => {
  const { t, mouth, action = null, actionWeight = 0, actionPhase = 0, meme = null, memeWeight = 0 } = args;
  const memeLook = setExpressions({ expr: null, exprWeight: 0, ...args, meme, memeWeight });
  const gestureLook = applyPose(vrm, { t, mouth, action, weight: actionWeight, phase: actionPhase, side: SIDE });
  setLook([memeLook, gestureLook]);
  vrm.update(1 / 30);
  symbols.update(vrm.humanoid.getNormalizedBoneNode("head"), meme, memeWeight, t);
  renderer.render(scene, camera);
  return renderer.domElement.toDataURL("image/png");
};

new GLTFLoader()
  .register((parser) => new VRMLoaderPlugin(parser))
  .load("./model.vrm", (gltf) => {
    vrm = gltf.userData.vrm;
    if (!vrm) {
      window.loadError = "model.vrm loaded but is not a VRM";
      return;
    }
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    VRMUtils.combineSkeletons(gltf.scene);
    if (vrm.lookAt) vrm.lookAt.autoUpdate = false;
    scene.add(vrm.scene);
    vrm.update(0);
    applyLook(vrm);
    setupLights(scene, renderer, frameCamera());
    symbols = new MemeSymbols(scene);
    window.__vrm = vrm;
    window.__THREE = THREE;
    window.ready = true;
  }, undefined, (err) => { window.loadError = String(err); });
