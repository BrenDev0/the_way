import * as THREE from 'three';

export { THREE };

export const clamp01 = (x) => Math.min(1, Math.max(0, x));
export const lerp = (a, b, t) => a + (b - a) * t;
export const progress = (t, start, duration) => clamp01((t - start) / duration);
export const easeOutCubic = (x) => 1 - Math.pow(1 - clamp01(x), 3);
export const easeInOutCubic = (x) => {
  x = clamp01(x);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
};
export const easeOutBack = (x) => {
  x = clamp01(x);
  return 1 + 2.70158 * Math.pow(x - 1, 3) + 1.70158 * Math.pow(x - 1, 2);
};
export const easeOutBounce = (x) => {
  x = clamp01(x);
  const n = 7.5625, d = 2.75;
  if (x < 1 / d) return n * x * x;
  if (x < 2 / d) return n * (x -= 1.5 / d) * x + 0.75;
  if (x < 2.5 / d) return n * (x -= 2.25 / d) * x + 0.9375;
  return n * (x -= 2.625 / d) * x + 0.984375;
};

export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const FONT = '"Liberation Sans", "DejaVu Sans", Arial, sans-serif';

export function textMesh(text, { size = 1, color = '#ffffff', stroke = null, strokeWidth = 0.1, glow = null, weight = 800, lineHeight = 1.15 } = {}) {
  const lines = String(text).split('\n');
  const px = 160;
  const font = `${weight} ${px}px ${FONT}`;
  const probe = document.createElement('canvas').getContext('2d');
  probe.font = font;
  const pad = px * (0.25 + (stroke ? strokeWidth : 0) + (glow ? 0.3 : 0));
  const w = Math.ceil(Math.max(...lines.map((l) => probe.measureText(l).width)) + pad * 2);
  const h = Math.ceil(lines.length * px * lineHeight + pad * 2);
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  ctx.font = font;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  lines.forEach((line, i) => {
    const y = pad + px * lineHeight * (i + 0.5);
    if (glow) {
      ctx.shadowColor = glow;
      ctx.shadowBlur = px * 0.28;
      ctx.fillStyle = color;
      ctx.fillText(line, w / 2, y);
      ctx.fillText(line, w / 2, y);
      ctx.shadowBlur = 0;
    }
    if (stroke) {
      ctx.lineWidth = px * strokeWidth * 2;
      ctx.strokeStyle = stroke;
      ctx.strokeText(line, w / 2, y);
    }
    ctx.fillStyle = color;
    ctx.fillText(line, w / 2, y);
  });
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  const height = (size * h) / px;
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry((height * w) / h, height),
    new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false, toneMapped: false }),
  );
  mesh.userData.width = (height * w) / h;
  return mesh;
}

export function fitWidth(object, maxWidth) {
  const box = new THREE.Box3().setFromObject(object);
  const width = box.max.x - box.min.x;
  if (width > maxWidth) object.scale.multiplyScalar(maxWidth / width);
  return object;
}

export function gradientTexture(top, bottom, size = 512) {
  const canvas = document.createElement('canvas');
  canvas.width = 4;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, size);
  g.addColorStop(0, top);
  g.addColorStop(1, bottom);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 4, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

export function createStage({ background = 0x000000, fov = 45, position = [0, 0, 10], lookAt = [0, 0, 0] } = {}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1);
  renderer.setSize(innerWidth, innerHeight);
  Object.assign(document.body.style, { margin: '0', overflow: 'hidden', background: '#000' });
  document.body.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  if (background !== null) scene.background = typeof background === 'object' ? background : new THREE.Color(background);
  const aspect = innerWidth / innerHeight;
  const wide = 16 / 9;
  const tall = aspect < wide ? 2 * THREE.MathUtils.radToDeg(Math.atan(Math.tan(THREE.MathUtils.degToRad(fov / 2)) * (wide / aspect))) : fov;
  const camera = new THREE.PerspectiveCamera(tall, aspect, 0.1, 300);
  camera.position.set(...position);
  camera.lookAt(...lookAt);
  scene.add(camera);
  const view = () => {
    const distance = camera.position.distanceTo(new THREE.Vector3(...lookAt));
    const height = 2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * distance;
    return { width: height * camera.aspect, height };
  };
  // a plane over the whole picture, for fading to (or from) a colour: stage.fade(0..1, colour)
  const veil = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0, depthTest: false, depthWrite: false, toneMapped: false }),
  );
  veil.renderOrder = 2000;
  veil.visible = false;
  camera.add(veil);
  const fade = (amount, color = 0x000000) => {
    const distance = camera.near * 2;
    const h = 2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * distance * 1.1;
    veil.position.set(0, 0, -distance);
    veil.scale.set(h * camera.aspect, h, 1);
    veil.visible = amount > 0.001;
    veil.material.opacity = Math.min(1, amount);
    veil.material.color.set(color);
  };
  // themes with shadows move them to follow the action; elsewhere this does nothing
  return { renderer, scene, camera, view, aspect, portrait: aspect < 1, fade, shadowsAt: () => {}, render: () => renderer.render(scene, camera) };
}
