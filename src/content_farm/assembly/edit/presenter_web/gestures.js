// Presenter body motion: an idle pose (breathing, sway) plus named gestures blended in by weight.
// Arms are placed with a two-bone IK onto hand targets given relative to the head / chest, so poses
// such as "hands clasped under the chin" stay correct on any VRM proportions.
// Normalized VRM space: the character faces +Z, its left is +X, rest pose is a T-pose.
import * as THREE from "three";

const TAU = Math.PI * 2;
const v = (x, y, z) => new THREE.Vector3(x, y, z);

// Idle: arms down, breathing, side-to-side sway. `side` = +1 when the presenter sits on the right.
export function idlePose(t, mouth) {
  return {
    hips: [0, 0, 0.035 * Math.sin((t * TAU) / 3.2)],
    spine: [0, 0, -0.045 * Math.sin((t * TAU) / 3.2)],
    chest: [0.02 * Math.sin(t * TAU * 0.25), 0, 0],
    neck: [0, 0.08 * Math.sin(t * TAU * 0.11), 0],
    head: [0.04 * Math.sin(t * TAU * 0.3) - 0.06 * mouth, 0, 0.03 * Math.sin(t * TAU * 0.21 + 1)],
    leftUpperArm: [0, 0, -1.2],
    rightUpperArm: [0, 0, 1.2],
    leftLowerArm: [0, 0, -0.15],
    rightLowerArm: [0, 0, 0.15],
  };
}

const bump = (p, edge = 0.15) => Math.min(1, p / edge, (1 - p) / edge);

// Each gesture: (phase 0..1, t seconds, side) => { bones: {name: [x,y,z]}, hands: {left|right: target}, look }
// Hand targets are functions of anchors {head, chest, hips} (world positions) returning a world point.
export const GESTURES = {
  sway: (p, t) => ({
    bones: { hips: [0, 0, 0.09 * Math.sin((t * TAU) / 1.6)], spine: [0, 0, -0.1 * Math.sin((t * TAU) / 1.6)],
             head: [0, 0, 0.06 * Math.sin((t * TAU) / 1.6)] },
  }),
  clap: (p, t) => {
    const gap = 0.012 + 0.07 * Math.abs(Math.sin(t * Math.PI * 3));
    return {
      bones: { head: [0.04, 0, 0] },
      hands: { left: (a) => a.chest.clone().add(v(gap, 0.04, 0.24)), right: (a) => a.chest.clone().add(v(-gap, 0.04, 0.24)) },
    };
  },
  think: (p, t) => ({
    bones: { head: [-0.08, 0.12, 0.14], neck: [0, 0.05, 0] },
    hands: { right: (a) => a.head.clone().add(v(-0.035, -0.17, 0.11)), left: (a) => a.chest.clone().add(v(-0.06, -0.17, 0.2)) },
    look: { pitch: 12, yaw: 10 },
  }),
  serious_study: () => ({
    bones: { head: [0.12, 0, 0], neck: [0.05, 0, 0], leftShoulder: [0, 0, 0.12], rightShoulder: [0, 0, -0.12] },
    hands: { left: (a) => a.head.clone().add(v(0.035, -0.19, 0.15)), right: (a) => a.head.clone().add(v(-0.035, -0.19, 0.15)) },
    look: { pitch: 6, yaw: 0 },
  }),
  point: (p, t, side) => ({
    bones: { head: [0, -0.15 * side, 0], spine: [0, -0.12 * side, 0] },
    hands: side > 0
      ? { right: (a) => a.chest.clone().add(v(-0.45, 0.14, 0.3)) }
      : { left: (a) => a.chest.clone().add(v(0.45, 0.14, 0.3)) },
    look: { pitch: 0, yaw: -18 * side },
  }),
  nod: (p) => ({ bones: { head: [0.16 * Math.max(0, Math.sin(p * TAU * 2)), 0, 0] } }),
  shrug: (p) => {
    const lift = 0.18 * bump(p, 0.3);
    return {
      bones: { leftShoulder: [0, 0, lift], rightShoulder: [0, 0, -lift], head: [0, 0, 0.12] },
      hands: { left: (a) => a.hips.clone().add(v(0.27, 0.16, 0.16)), right: (a) => a.hips.clone().add(v(-0.27, 0.16, 0.16)) },
    };
  },
  facepalm: () => ({
    bones: { head: [0.22, 0, 0.05], neck: [0.08, 0, 0] },
    hands: { right: (a) => a.head.clone().add(v(0.0, -0.06, 0.14)) },
  }),
  wave: (p, t, side) => {
    const sway = 0.045 * Math.sin(t * TAU * 2.2);
    return {
      bones: { head: [0, 0, -0.06 * side] },
      hands: side > 0
        ? { right: (a) => a.head.clone().add(v(-0.24 + sway, 0.0, 0.06)) }
        : { left: (a) => a.head.clone().add(v(0.24 + sway, 0.0, 0.06)) },
    };
  },
  cheer: (p, t) => {
    const pump = 0.05 * Math.sin(t * TAU * 2);
    return {
      bones: { head: [-0.06, 0, 0] },
      hands: { left: (a) => a.chest.clone().add(v(0.17, 0.27 + pump, 0.12)), right: (a) => a.chest.clone().add(v(-0.17, 0.27 - pump, 0.12)) },
    };
  },
};

const ARM = {
  left: { upper: "leftUpperArm", lower: "leftLowerArm", hand: "leftHand", pole: v(0.35, -1, -0.45) },
  right: { upper: "rightUpperArm", lower: "rightLowerArm", hand: "rightHand", pole: v(-0.35, -1, -0.45) },
};

const tmpQ = new THREE.Quaternion();
const eulerQ = (e) => tmpQ.clone().setFromEuler(new THREE.Euler(e[0], e[1], e[2]));

// Point `bone` (its child direction) at world point `target` by rotating it in world space.
function aim(bone, child, target) {
  bone.updateWorldMatrix(true, true);
  const from = bone.getWorldPosition(v(0, 0, 0));
  const current = child.getWorldPosition(v(0, 0, 0)).sub(from).normalize();
  const desired = target.clone().sub(from).normalize();
  const delta = new THREE.Quaternion().setFromUnitVectors(current, desired);
  const world = bone.getWorldQuaternion(new THREE.Quaternion());
  const parent = bone.parent.getWorldQuaternion(new THREE.Quaternion());
  bone.quaternion.copy(parent.invert().multiply(delta.multiply(world)));
  bone.updateWorldMatrix(false, true);
}

// Two-bone IK: returns local quaternions {upper, lower} that put the hand on `target`.
function solveArm(humanoid, arm, target) {
  const upper = humanoid.getNormalizedBoneNode(arm.upper);
  const lower = humanoid.getNormalizedBoneNode(arm.lower);
  const hand = humanoid.getNormalizedBoneNode(arm.hand);
  upper.quaternion.identity();
  lower.quaternion.identity();
  upper.updateWorldMatrix(true, true);
  const s = upper.getWorldPosition(v(0, 0, 0));
  const a = lower.getWorldPosition(v(0, 0, 0)).distanceTo(s);
  const b = hand.getWorldPosition(v(0, 0, 0)).distanceTo(lower.getWorldPosition(v(0, 0, 0)));
  const toTarget = target.clone().sub(s);
  const d = Math.min(Math.max(toTarget.length(), Math.abs(a - b) + 1e-3), a + b - 1e-3);
  const dir = toTarget.normalize();
  const cosA = (a * a + d * d - b * b) / (2 * a * d);
  const bend = arm.pole.clone().sub(dir.clone().multiplyScalar(arm.pole.dot(dir))).normalize();
  const elbow = s.clone().add(dir.clone().multiplyScalar(a * cosA)).add(bend.multiplyScalar(a * Math.sqrt(Math.max(0, 1 - cosA * cosA))));
  aim(upper, lower, elbow);
  aim(lower, hand, s.clone().add(dir.multiplyScalar(d)));
  return { upper: upper.quaternion.clone(), lower: lower.quaternion.clone() };
}

function anchors(humanoid) {
  const at = (name) => humanoid.getNormalizedBoneNode(name).getWorldPosition(v(0, 0, 0));
  return { head: at("head"), chest: at("chest"), hips: at("hips") };
}

// Apply idle + gesture to the normalized rig. Returns the gesture's eye look ({pitch, yaw} degrees) or null.
export function applyPose(vrm, { t, mouth, action, weight, phase, side }) {
  const humanoid = vrm.humanoid;
  const idle = idlePose(t, mouth);
  const gesture = action && GESTURES[action] ? GESTURES[action](phase, t, side) : { bones: {} };
  const names = new Set([...Object.keys(idle), ...Object.keys(gesture.bones || {})]);
  const idleQ = {};
  for (const name of names) {
    const node = humanoid.getNormalizedBoneNode(name);
    if (!node) continue;
    idleQ[name] = eulerQ(idle[name] || [0, 0, 0]);
    const target = gesture.bones && gesture.bones[name] ? eulerQ(gesture.bones[name]) : idleQ[name];
    node.quaternion.copy(idleQ[name].clone().slerp(target, weight));
  }
  const hands = gesture.hands || {};
  if (Object.keys(hands).length && weight > 0) {
    vrm.scene.updateMatrixWorld(true);
    const a = anchors(humanoid);
    for (const [sideName, targetFn] of Object.entries(hands)) {
      const arm = ARM[sideName];
      const solved = solveArm(humanoid, arm, targetFn(a));
      const upper = humanoid.getNormalizedBoneNode(arm.upper);
      const lower = humanoid.getNormalizedBoneNode(arm.lower);
      upper.quaternion.copy(idleQ[arm.upper].clone().slerp(solved.upper, weight));
      lower.quaternion.copy(idleQ[arm.lower].clone().slerp(solved.lower, weight));
    }
  }
  return gesture.look ? { pitch: gesture.look.pitch * weight, yaw: gesture.look.yaw * weight } : null;
}
