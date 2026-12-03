// Presenter look: lights with soft shadows, and MToon tuning for shade depth, rim light and outlines.
import * as THREE from "three";
import { addFabric, boldLashes } from "./detail.js";

const SKIP = /face|eye|mouth|brow|lash|line/i;  // keep the face as authored

export function setupLights(scene, renderer, focus) {
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  scene.add(new THREE.HemisphereLight(0xfff6f0, 0x8090b0, 0.35));
  const key = new THREE.DirectionalLight(0xfff3e6, 2.1);
  key.position.set(focus.x - 1.9, focus.y + 1.5, focus.z + 1.1);
  key.target.position.copy(focus);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.camera.left = key.shadow.camera.bottom = -0.8;
  key.shadow.camera.right = key.shadow.camera.top = 0.8;
  key.shadow.camera.near = 0.5;
  key.shadow.camera.far = 6;
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.015;
  key.shadow.radius = 3;
  scene.add(key, key.target);
  const fill = new THREE.DirectionalLight(0xc8d8ff, 0.6);
  fill.position.set(focus.x + 1.5, focus.y + 0.3, focus.z + 1.2);
  scene.add(fill);
  const rim = new THREE.DirectionalLight(0xffc0e0, 1.1);
  rim.position.set(focus.x + 0.8, focus.y + 1.2, focus.z - 1.6);
  scene.add(rim);
}

function tuneSurface(material) {
  material.shadingToonyFactor = 0.72;
  material.shadingShiftFactor = Math.min(material.shadingShiftFactor, -0.3);
  const base = material.color || new THREE.Color(1, 1, 1);
  material.shadeColorFactor = new THREE.Color(base.r * 0.7, base.g * 0.66, base.b * 0.8);
  material.parametricRimColorFactor = new THREE.Color(0.32, 0.2, 0.28);
  material.parametricRimFresnelPowerFactor = 3.5;
  material.parametricRimLiftFactor = 0.05;
  material.rimLightingMixFactor = 0.6;
}

function tuneOutline(material) {
  material.outlineWidthMode = "worldCoordinates";
  material.outlineWidthFactor = 0.0022;
  material.outlineColorFactor = new THREE.Color(0.16, 0.11, 0.14);
  material.outlineLightingMixFactor = 0.4;
}

// Parts added in Blender come in as standard PBR materials: keep them matte and two-sided
// (sleeve and bag interiors would otherwise render black).
function matte(material) {
  material.side = THREE.DoubleSide;
  material.roughness = 0.92;
  material.metalness = 0;
  material.envMapIntensity = 0;
}

export function applyLook(vrm) {
  vrm.scene.traverse((object) => {
    if (!object.isMesh) return;
    object.castShadow = true;
    object.receiveShadow = true;
    if (object.material && object.material.isMeshStandardMaterial) matte(object.material);
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) {
      boldLashes(material);
      if (material.isMeshStandardMaterial) addFabric(material);
      if (!material.isMToonMaterial || SKIP.test(material.name)) continue;
      addFabric(material);
      if (material.isOutline) tuneOutline(material);
      else tuneSurface(material);
    }
  });
}
