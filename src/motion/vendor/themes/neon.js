import * as THREE from 'three';
import { createStage as baseStage, gradientTexture, rng, textMesh } from './common.js';

export * from './common.js';

export const COLORS = {
  pink: 0xff2bd6, cyan: 0x00f0ff, purple: 0x8b2bff, yellow: 0xffe600,
  orange: 0xff7a00, blue: 0x2b6bff, green: 0x2bff88, white: 0xffffff,
};

const hex = (color) => COLORS[color] ?? color;
const css = (color) => `#${new THREE.Color(hex(color)).getHexString()}`;

export function glow(color = 'pink', size = 4, intensity = 1) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext('2d');
  const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, `${css(color)}ff`);
  g.addColorStop(0.35, `${css(color)}55`);
  g.addColorStop(1, `${css(color)}00`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: new THREE.CanvasTexture(canvas), blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, opacity: intensity,
  }));
  sprite.scale.setScalar(size);
  return sprite;
}

const tubeGeometry = new THREE.CylinderGeometry(1, 1, 1, 6);
const jointGeometry = new THREE.SphereGeometry(1, 8, 6);

export function neonObject(geometry, color = 'cyan', { radius = 0.04, glowSize = 0, fill = true } = {}) {
  const group = new THREE.Group();
  if (fill) group.add(new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: 0x07010f })));
  const material = new THREE.MeshBasicMaterial({ color: hex(color), toneMapped: false });
  const edges = new THREE.EdgesGeometry(geometry, 20).attributes.position;
  const up = new THREE.Vector3(0, 1, 0);
  const seen = new Set();
  for (let i = 0; i < edges.count; i += 2) {
    const a = new THREE.Vector3().fromBufferAttribute(edges, i);
    const b = new THREE.Vector3().fromBufferAttribute(edges, i + 1);
    const tube = new THREE.Mesh(tubeGeometry, material);
    tube.scale.set(radius, a.distanceTo(b), radius);
    tube.position.copy(a).add(b).multiplyScalar(0.5);
    tube.quaternion.setFromUnitVectors(up, b.clone().sub(a).normalize());
    group.add(tube);
    for (const p of [a, b]) {
      const key = `${p.x.toFixed(3)},${p.y.toFixed(3)},${p.z.toFixed(3)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const joint = new THREE.Mesh(jointGeometry, material);
      joint.scale.setScalar(radius);
      joint.position.copy(p);
      group.add(joint);
    }
  }
  if (glowSize) group.add(glow(color, glowSize, 0.5));
  return group;
}

export function neonText(text, color = 'pink', { size = 1.2 } = {}) {
  return textMesh(text, { size, color: '#ffffff', glow: css(color) });
}

export function grid({ color = 'pink', size = 120, divisions = 60, speed = 6, y = 0 } = {}) {
  const helper = new THREE.GridHelper(size, divisions, hex(color), hex(color));
  helper.position.y = y;
  const cell = size / divisions;
  helper.userData.update = (t) => { helper.position.z = (t * speed) % cell; };
  return helper;
}

export function sun({ top = 'yellow', bottom = 'pink', radius = 10 } = {}) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 512;
  const ctx = canvas.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, css(top));
  g.addColorStop(1, css(bottom));
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(256, 256, 250, 0, Math.PI * 2);
  ctx.fill();
  ctx.globalCompositeOperation = 'destination-out';
  for (let i = 0; i < 7; i++) ctx.fillRect(0, 290 + i * 32, 512, 4 + i * 2.6);
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(radius * 2, radius * 2),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(canvas), transparent: true, fog: false }),
  );
  return mesh;
}

export function stars(count = 220, { seed = 1, spread = 120, height = 60 } = {}) {
  const random = rng(seed);
  const points = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    points[i * 3] = (random() - 0.5) * spread;
    points[i * 3 + 1] = 8 + random() * height;
    points[i * 3 + 2] = -60 - random() * 30;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(points, 3));
  return new THREE.Points(geometry, new THREE.PointsMaterial({ color: 0xffffff, size: 0.35, fog: false }));
}

export const pulse = (t, bpm = 120) => Math.pow(0.5 + 0.5 * Math.cos(2 * Math.PI * t * (bpm / 60)), 4);

export function createStage(options = {}) {
  const stage = baseStage({
    background: gradientTexture('#0a0020', '#4a0f6b'), fov: 50, position: [0, 4, 13], lookAt: [0, 4.5, 0], ...options,
  });
  stage.scene.fog = new THREE.Fog(0x1a0030, 35, 110);
  return stage;
}
