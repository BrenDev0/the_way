import * as THREE from 'three';
import { play as playPlan } from './plan.js';
import { createStage as baseStage, easeOutBounce, progress } from './common.js';
import { canvasTexture, css, kit } from './world.js';

export * from './common.js';
export { walkPath, followPose, aim, cameraPath, closing, drawFitted } from './world.js';

export const COLORS = {
  red: 0xd01012, blue: 0x0d69ab, yellow: 0xf5cd2f, green: 0x237841, orange: 0xfe8a18,
  white: 0xf4f4f4, black: 0x1b2a34, lime: 0xa5ca18, pink: 0xff87b5, sand: 0xe4cd9e,
  gray: 0xa0a5a9, darkgray: 0x6b7378, tan: 0xd9bb7b, azure: 0x36aebf, brown: 0x7c503a,
};
const hex = (c) => COLORS[c] ?? c;

const studGeometry = new THREE.CylinderGeometry(0.3, 0.3, 0.18, 20);
const plastic = new Map();

function plasticMaterial(color) {
  const key = new THREE.Color(hex(color)).getHex();
  if (!plastic.has(key)) {
    plastic.set(key, new THREE.MeshPhysicalMaterial({ color: key, roughness: 0.32, clearcoat: 0.6, clearcoatRoughness: 0.2 }));
  }
  return plastic.get(key);
}

// Studs on top of a w x d (studs) area, as one instanced mesh: one draw call however many studs.
function studs(w, d, material, top) {
  const count = Math.max(0, Math.round(w) * Math.round(d));
  const mesh = new THREE.InstancedMesh(studGeometry, material, count);
  const m = new THREE.Matrix4();
  let n = 0;
  for (let i = 0; i < Math.round(w); i++) {
    for (let j = 0; j < Math.round(d); j++) {
      m.makeTranslation(-w / 2 + 0.5 + i, top + 0.09, -d / 2 + 0.5 + j);
      mesh.setMatrixAt(n++, m);
    }
  }
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

export function brick(w, d, color = 'red', { plate = false } = {}) {
  const h = plate ? 0.4 : 1.2;
  const material = plasticMaterial(color);
  const group = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
  body.position.y = h / 2;
  body.castShadow = true;
  body.receiveShadow = true;
  group.add(body);
  group.add(studs(w, d, material, h));
  group.userData.height = h;
  return group;
}

export function snapIn(object, t, start, y = 0, { duration = 0.7, height = 9 } = {}) {
  object.visible = t >= start;
  object.position.y = y + (1 - easeOutBounce(progress(t, start, duration))) * height;
  return object;
}

// Plastic with the seams of stacked bricks, for walls: rows 1.2 high, joints staggered.
const seamed = new Map();
function wallMaterial(color, w, h) {
  const key = `${new THREE.Color(hex(color)).getHex()}`;
  if (!seamed.has(key)) {
    const texture = canvasTexture(256, 256, (ctx, W, H) => {
      ctx.fillStyle = css(hex(color));
      ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = 'rgba(0,0,0,0.16)';
      for (let row = 0; row < 4; row++) {
        ctx.fillRect(0, row * 64, W, 3);
        const shift = row % 2 ? 64 : 0;
        for (let x = shift; x < W; x += 128) ctx.fillRect(x, row * 64, 3, 64);
      }
      ctx.fillStyle = 'rgba(255,255,255,0.10)';
      for (let row = 0; row < 4; row++) ctx.fillRect(0, row * 64 + 4, W, 2);
    });
    texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
    seamed.set(key, texture);
  }
  const map = seamed.get(key).clone();
  map.needsUpdate = true;
  map.repeat.set(Math.max(1, w / 4.8), Math.max(1, h / 4.8));
  return new THREE.MeshStandardMaterial({ map, roughness: 0.3 });
}

// A baseplate seen from above: a stud every unit, drawn on a texture (thousands of real studs
// would be too slow to render).
function studTexture(color) {
  const texture = canvasTexture(64, 64, (ctx, W, H) => {
    ctx.fillStyle = css(hex(color));
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = 'rgba(0,0,0,0.22)';
    ctx.beginPath(); ctx.ellipse(34, 36, 19, 17, 0, 0, 7); ctx.fill();
    ctx.fillStyle = css(new THREE.Color(hex(color)).offsetHSL(0, 0, 0.06));
    ctx.beginPath(); ctx.arc(32, 32, 19, 0, 7); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.35)';
    ctx.beginPath(); ctx.arc(27, 26, 7, 0, 7); ctx.fill();
  });
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  return texture;
}

const STUDDED = new Set(['goods', 'leaves', 'awning']);

export const style = {
  name: 'blocks',
  shadows: true,
  night: false,
  rounded: false,
  signGlow: 0.25,
  palette: {
    road: COLORS.darkgray, sidewalk: COLORS.gray, curb: COLORS.white, line: COLORS.white, ground: COLORS.green,
    trim: COLORS.white, door: COLORS.blue, handle: COLORS.yellow, metal: COLORS.black,
    shopWalls: [COLORS.sand, COLORS.azure, COLORS.tan, COLORS.white, COLORS.orange, COLORS.pink],
    signs: [COLORS.blue, COLORS.red, COLORS.black, COLORS.green],
    sign: COLORS.black, signText: '#ffffff', awnings: [COLORS.red, COLORS.yellow, COLORS.blue, COLORS.green],
    goods: [COLORS.red, COLORS.yellow, COLORS.blue, COLORS.lime, COLORS.orange, COLORS.pink],
    interior: 0xfff1d6, interiorFloor: COLORS.tan, lampLight: 0xffe6b0,
    windowLit: '#ffe9a8', windowDark: '#5b88a8',
    leaves: COLORS.green, trunk: COLORS.brown,
    roomWall: COLORS.white, roomFloor: COLORS.tan, furniture: COLORS.brown, accent: COLORS.blue,
    skin: 0xf2c79b, shirt: COLORS.red, pants: COLORS.blue, hair: COLORS.brown, shoes: COLORS.black, eyes: '#1b2a34',
  },
  material(color, kind, w = 1, h = 1, d = 1) {
    if (kind === 'wall' && w * h > 6) return wallMaterial(color, w, h);
    if (kind === 'road') return new THREE.MeshStandardMaterial({ color: hex(color), roughness: 0.4 });
    if (kind === 'sidewalk') {
      const map = studTexture(color);
      map.repeat.set(w, d);
      return new THREE.MeshStandardMaterial({ map, roughness: 0.45 });
    }
    return plasticMaterial(color);
  },
  facadeMaterial(map) { return new THREE.MeshStandardMaterial({ map, roughness: 0.3 }); },
  roomMaterial(color) { return new THREE.MeshLambertMaterial({ color, emissive: color, emissiveIntensity: 0.35, side: THREE.DoubleSide }); },
  glass() { return new THREE.MeshPhysicalMaterial({ color: 0xbfe6ff, roughness: 0.05, transparent: true, opacity: 0.28, depthWrite: false }); },
  signMaterial(map, lit) { return new THREE.MeshStandardMaterial({ map, roughness: 0.4, emissive: 0xffffff, emissiveMap: map, emissiveIntensity: lit }); },
  finish(mesh, color, kind) {
    const p = mesh.geometry.parameters ?? {};
    if (STUDDED.has(kind) && p.width && p.depth && p.width * p.depth <= 48 && p.width >= 0.9) {
      mesh.add(studs(Math.round(p.width), Math.round(p.depth), mesh.material, p.height / 2));
    }
    return mesh;
  },
  ground(w, d) {
    const map = studTexture(this.palette.ground);
    map.repeat.set(w, d);
    const plate = new THREE.Mesh(new THREE.PlaneGeometry(w, d), new THREE.MeshStandardMaterial({ map, roughness: 0.5 }));
    plate.rotation.x = -Math.PI / 2;
    plate.position.y = -0.03;
    plate.receiveShadow = true;
    return plate;
  },
};

export const pieces = kit(style);

// a whole scene from a plan (sets, people, actions, shots): see ReadVideoTheme
export const play = (plan) => playPlan(plan, { pieces, createStage, style });
export const { block, signText, iconSign, shopFront, building, tree, lampPost, street, shoppingStreet, person } = pieces;
export const { podcastStudio, office, cafe, room, table, desk, chair, stool, sofa, counter, shelf, plant, floorLamp, pendantLight, rug, monitor, laptop, microphone, mug, acousticPanels, wallSign, poster, onAirLight, clock, box, paperStack, printer, coffeeMachine } = pieces;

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
  stage.scene.add(sun.target);
  stage.scene.fog = new THREE.Fog(0xbfe6ff, 45, 110);
  stage.sun = sun;
  // the shadows cover 32 x 32 units round one point: keep it on what the camera looks at
  stage.shadowsAt = (x, z) => {
    sun.position.set(x + 7, 14, z + 9);
    sun.target.position.set(x, 0, z);
  };
  return stage;
}
