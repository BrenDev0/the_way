import * as THREE from 'three';
import { play as playPlan } from './plan.js';
import { createStage as baseStage, gradientTexture, rng, textMesh } from './common.js';
import { kit } from './world.js';

export * from './common.js';
export { walkPath, followPose, aim, cameraPath, closing, drawFitted } from './world.js';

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

// The street pieces (world.js) drawn the anime way: flat toon colours with ink outlines, rounded
// people with big eyes, bright flat signs.
const toonCache = new Map();
const cachedToon = (color) => {
  const key = new THREE.Color(COLORS[color] ?? color).getHex();
  if (!toonCache.has(key)) toonCache.set(key, toon(key));
  return toonCache.get(key);
};

export const style = {
  name: 'anime',
  shadows: false,
  night: false,
  rounded: true,
  signGlow: 0,
  palette: {
    road: 0x5b6b9a, sidewalk: 0xe8ecff, curb: 0xffffff, line: 0xffffff, ground: 0x9fe0a0,
    trim: 0xffffff, door: 0x3a6bff, handle: 0xffe03a, metal: 0x14121c,
    shopWalls: [0xffd6e7, 0xfff2b3, 0xc9f2ff, 0xd9ccff, 0xffe0c2, 0xc8ffd9],
    signs: [0x14121c, 0xff3b4e, 0x3a6bff, 0x9b5cff],
    sign: 0x14121c, signText: '#ffffff', awnings: [0xff6fb5, 0xff9a1f, 0x2fd3ff, 0x35d07f],
    goods: [0xff3b4e, 0xffe03a, 0x2fd3ff, 0x35d07f, 0x9b5cff, 0xff9a1f],
    interior: 0xfff3dc, interiorFloor: 0xf2c28b, lampLight: 0xfff0b8,
    windowLit: '#fff3a8', windowDark: '#7fb2ff',
    leaves: 0x35d07f, trunk: 0x8a5a3c,
    roomWall: 0xfff3dc, roomFloor: 0xd9a46b, furniture: 0x8a5a3c, accent: 0x3a6bff,
    skin: 0xffe0c8, shirt: 0x2fd3ff, pants: 0x3a3f73, hair: 0x2a2440, shoes: 0x14121c, eyes: '#14121c',
  },
  material(color) { return cachedToon(color); },
  facadeMaterial(map) { return new THREE.MeshToonMaterial({ map, gradientMap: steps }); },
  roomMaterial(color) { return new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide }); },
  glass() { return new THREE.MeshBasicMaterial({ color: 0xbfeaff, transparent: true, opacity: 0.25, depthWrite: false }); },
  signMaterial(map) { return new THREE.MeshBasicMaterial({ map }); },
  finish(mesh, color, kind) {
    // big flat walls get a thin line, people and small things a bold one
    const p = mesh.geometry.parameters ?? {};
    const big = Math.max(p.width ?? 0, p.height ?? 0, p.depth ?? 0) > 3;
    if (kind === 'road' || kind === 'line' || kind === 'sidewalk') return mesh;
    return outlined(mesh, { width: big ? 0.035 : kind === 'skin' || kind === 'cloth' || kind === 'hair' || kind === 'shoe' ? 0.03 : 0.025 });
  },
  ground(w, d) {
    const plane = new THREE.Mesh(new THREE.PlaneGeometry(w, d), new THREE.MeshBasicMaterial({ color: this.palette.ground }));
    plane.rotation.x = -Math.PI / 2;
    plane.position.y = -0.03;
    return plane;
  },
};

export const pieces = kit(style);

// a whole scene from a plan (sets, people, actions, shots): see ReadVideoTheme
export const play = (plan) => playPlan(plan, { pieces, createStage, style });
export const { block, signText, iconSign, shopFront, building, tree, lampPost, street, shoppingStreet, person } = pieces;
export const { podcastStudio, office, cafe, room, table, desk, chair, stool, sofa, counter, shelf, plant, floorLamp, pendantLight, rug, monitor, laptop, microphone, mug, acousticPanels, wallSign, poster, onAirLight, clock, box, paperStack, printer, coffeeMachine } = pieces;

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
  stage.scene.fog = new THREE.Fog(0xbfeaff, 45, 110);
  stage.shadowsAt = () => {};
  return stage;
}
