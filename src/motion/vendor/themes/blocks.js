import * as THREE from 'three';
import { createStage as baseStage, easeOutBounce, progress } from './common.js';

export * from './common.js';

export const COLORS = {
  red: 0xd01012, blue: 0x0d69ab, yellow: 0xf5cd2f, green: 0x237841, orange: 0xfe8a18,
  white: 0xf4f4f4, black: 0x1b2a34, lime: 0xa5ca18, pink: 0xff87b5, sand: 0xe4cd9e,
};

const studGeometry = new THREE.CylinderGeometry(0.3, 0.3, 0.18, 24);

export function brick(w, d, color = 'red', { plate = false } = {}) {
  const h = plate ? 0.4 : 1.2;
  const material = new THREE.MeshPhysicalMaterial({
    color: COLORS[color] ?? color, roughness: 0.32, clearcoat: 0.7, clearcoatRoughness: 0.18,
  });
  const group = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  body.position.y = h / 2;
  group.add(body);
  for (let i = 0; i < w; i++) {
    for (let j = 0; j < d; j++) {
      const stud = new THREE.Mesh(studGeometry, material);
      stud.position.set(-w / 2 + 0.5 + i, h + 0.09, -d / 2 + 0.5 + j);
      group.add(stud);
    }
  }
  group.traverse((o) => { o.castShadow = true; o.receiveShadow = true; });
  group.userData.height = h;
  return group;
}

export function snapIn(object, t, start, y = 0, { duration = 0.7, height = 9 } = {}) {
  object.visible = t >= start;
  object.position.y = y + (1 - easeOutBounce(progress(t, start, duration))) * height;
  return object;
}

export function createStage(options = {}) {
  const stage = baseStage({ background: 0xbfe6ff, position: [9, 9, 15], lookAt: [0, 1.5, 0], ...options });
  stage.renderer.shadowMap.enabled = true;
  stage.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  stage.scene.add(new THREE.HemisphereLight(0xffffff, 0x8fa9bd, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 2.4);
  sun.position.set(7, 14, 9);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -16, right: 16, top: 16, bottom: -16, near: 1, far: 50 });
  sun.shadow.bias = -0.0005;
  stage.scene.add(sun);
  return stage;
}
