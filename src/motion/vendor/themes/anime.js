import * as THREE from 'three';
import { createStage as baseStage, gradientTexture, rng, textMesh } from './common.js';

export * from './common.js';

export const COLORS = {
  red: 0xff3b4e, orange: 0xff9a1f, yellow: 0xffe03a, green: 0x35d07f, cyan: 0x2fd3ff,
  blue: 0x3a6bff, purple: 0x9b5cff, pink: 0xff6fb5, white: 0xffffff, ink: 0x14121c,
};

const steps = new THREE.DataTexture(new Uint8Array([70, 150, 255]), 3, 1, THREE.RedFormat);
steps.minFilter = steps.magFilter = THREE.NearestFilter;
steps.needsUpdate = true;

export const toon = (color) => new THREE.MeshToonMaterial({ color: COLORS[color] ?? color, gradientMap: steps });

function smoothed(geometry) {
  const copy = geometry.clone();
  const position = copy.attributes.position;
  const normal = copy.attributes.normal;
  const sums = new Map();
  const key = (i) => `${position.getX(i).toFixed(4)},${position.getY(i).toFixed(4)},${position.getZ(i).toFixed(4)}`;
  for (let i = 0; i < position.count; i++) {
    const sum = sums.get(key(i)) ?? new THREE.Vector3();
    sum.add(new THREE.Vector3(normal.getX(i), normal.getY(i), normal.getZ(i)));
    sums.set(key(i), sum);
  }
  for (let i = 0; i < position.count; i++) {
    const n = sums.get(key(i)).clone().normalize();
    normal.setXYZ(i, n.x, n.y, n.z);
  }
  return copy;
}

export function outlined(mesh, { color = COLORS.ink, width = 0.08 } = {}) {
  const hull = new THREE.Mesh(
    smoothed(mesh.geometry),
    new THREE.ShaderMaterial({
      uniforms: { color: { value: new THREE.Color(color) }, width: { value: width } },
      vertexShader: 'uniform float width; void main() { gl_Position = projectionMatrix * modelViewMatrix * vec4(position + normal * width, 1.0); }',
      fragmentShader: 'uniform vec3 color; void main() { gl_FragColor = vec4(color, 1.0); }',
      side: THREE.BackSide,
    }),
  );
  mesh.add(hull);
  return mesh;
}

export function hero(geometry, color, outline = {}) {
  return outlined(new THREE.Mesh(geometry, toon(color)), outline);
}

export function impactText(text, { size = 1.6, color = '#ffe03a', stroke = '#14121c' } = {}) {
  const mesh = textMesh(text, { size, color, stroke, strokeWidth: 0.16 });
  mesh.rotation.z = -0.07;
  return mesh;
}

export function shakeOffset(t, start, duration, amount = 0.3) {
  const left = 1 - Math.min(1, Math.max(0, (t - start) / duration));
  if (t < start || left <= 0) return { x: 0, y: 0 };
  const frame = Math.floor(t * 30);
  const random = rng(frame * 31 + 7);
  return { x: (random() - 0.5) * 2 * amount * left, y: (random() - 0.5) * 2 * amount * left };
}

export function speedLines(stage, { color = '#ffffff', count = 70, fps = 12, inner = 0.3 } = {}) {
  const distance = 5;
  const { camera } = stage;
  const height = 2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * distance;
  const width = height * camera.aspect;
  const canvas = document.createElement('canvas');
  canvas.width = 1024;
  canvas.height = Math.round(1024 / camera.aspect);
  const ctx = canvas.getContext('2d');
  const texture = new THREE.CanvasTexture(canvas);
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthTest: false, depthWrite: false }),
  );
  mesh.position.z = -distance;
  mesh.renderOrder = 999;
  mesh.visible = false;
  camera.add(mesh);
  let drawn = -1;
  const reach = Math.hypot(canvas.width, canvas.height) / 2;
  return {
    mesh,
    update(t, visible = true) {
      mesh.visible = visible;
      const frame = Math.floor(t * fps);
      if (!visible || frame === drawn) return;
      drawn = frame;
      const random = rng(frame * 7919 + 1);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = color;
      for (let i = 0; i < count; i++) {
        const angle = random() * Math.PI * 2;
        const spread = 0.004 + random() * 0.018;
        const from = reach * (inner + random() * 0.25);
        ctx.beginPath();
        ctx.moveTo(canvas.width / 2 + Math.cos(angle - spread) * reach * 1.3, canvas.height / 2 + Math.sin(angle - spread) * reach * 1.3);
        ctx.lineTo(canvas.width / 2 + Math.cos(angle + spread) * reach * 1.3, canvas.height / 2 + Math.sin(angle + spread) * reach * 1.3);
        ctx.lineTo(canvas.width / 2 + Math.cos(angle) * from, canvas.height / 2 + Math.sin(angle) * from);
        ctx.fill();
      }
      texture.needsUpdate = true;
    },
  };
}

export function createStage(options = {}) {
  const stage = baseStage({
    background: gradientTexture('#2b6bff', '#bfeaff'), position: [0, 1.5, 12], lookAt: [0, 1, 0], ...options,
  });
  stage.scene.add(new THREE.AmbientLight(0xffffff, 1.1));
  const key = new THREE.DirectionalLight(0xffffff, 2.8);
  key.position.set(5, 8, 7);
  stage.scene.add(key);
  const overlay = new THREE.Mesh(
    new THREE.PlaneGeometry(40, 40),
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, depthTest: false, depthWrite: false }),
  );
  overlay.position.z = -1;
  overlay.renderOrder = 1000;
  overlay.visible = false;
  stage.camera.add(overlay);
  stage.flash = (amount) => {
    overlay.visible = amount > 0.001;
    overlay.material.opacity = Math.min(1, amount);
  };
  stage.setSky = (top, bottom) => { stage.scene.background = gradientTexture(top, bottom); };
  return stage;
}
