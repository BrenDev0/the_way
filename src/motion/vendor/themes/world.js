// Ready-made pieces for scenes with places and people: a street of shops, buildings, a person who
// walks and looks around, a shop front with a sign, a window and a door that opens onto a room,
// and camera moves. Each theme binds them to its own look (kit(style)), so a scene asks for
// "a person" or "a shop front" and gets one drawn in bricks, cel-shaded or in neon -- tested
// pieces, instead of geometry invented for every video.
//
// Conventions: 1 unit = about 1 metre; y is up and the ground is y = 0; a street runs along z and
// "forward" down it is -z; a piece's own front faces +z before it is placed.

import * as THREE from 'three';
import { clamp01, easeInOutCubic, lerp, rng } from './common.js';
import { interiorKit } from './interior.js';

const FONT = '"Liberation Sans", "DejaVu Sans", Arial, sans-serif';
const vec = (a) => (a instanceof THREE.Vector3 ? a.clone() : new THREE.Vector3(...a));
export const css = (c) => `#${new THREE.Color(c).getHexString()}`;

export function canvasTexture(width, height, draw) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  draw(canvas.getContext('2d'), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

// Writes text as large as it fits in a box, centred, on a 2D canvas.
export function drawFitted(ctx, text, x, y, w, h, { color = '#ffffff', weight = 800, stroke = null, strokeWidth = 0.08, glow = null } = {}) {
  const lines = String(text).split('\n');
  let size = h / (lines.length * 1.18);
  ctx.font = `${weight} ${size}px ${FONT}`;
  const widest = Math.max(...lines.map((line) => ctx.measureText(line).width));
  if (widest > w) size *= w / widest;
  ctx.font = `${weight} ${size}px ${FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  lines.forEach((line, i) => {
    const ly = y + h / 2 + (i - (lines.length - 1) / 2) * size * 1.18;
    if (glow) {
      ctx.shadowColor = glow;
      ctx.shadowBlur = size * 0.4;
      ctx.fillStyle = color;
      ctx.fillText(line, x + w / 2, ly);
      ctx.fillText(line, x + w / 2, ly);
      ctx.shadowBlur = 0;
    }
    if (stroke) {
      ctx.lineWidth = size * strokeWidth * 2;
      ctx.strokeStyle = stroke;
      ctx.strokeText(line, x + w / 2, ly);
    }
    ctx.fillStyle = color;
    ctx.fillText(line, x + w / 2, ly);
  });
}

// Small pictures for the signs of shops that have no name in the storyboard: a sign there must
// not carry words nobody approved.
const ICONS = {
  cup(ctx, x, y, s) { ctx.fillRect(x - s * 0.3, y - s * 0.25, s * 0.5, s * 0.5); ctx.lineWidth = s * 0.08; ctx.beginPath(); ctx.arc(x + s * 0.25, y, s * 0.14, -1.4, 1.4); ctx.stroke(); },
  shirt(ctx, x, y, s) { ctx.beginPath(); ctx.moveTo(x - s * 0.4, y - s * 0.2); ctx.lineTo(x - s * 0.15, y - s * 0.35); ctx.lineTo(x + s * 0.15, y - s * 0.35); ctx.lineTo(x + s * 0.4, y - s * 0.2); ctx.lineTo(x + s * 0.28, y - s * 0.05); ctx.lineTo(x + s * 0.2, y - s * 0.1); ctx.lineTo(x + s * 0.2, y + s * 0.35); ctx.lineTo(x - s * 0.2, y + s * 0.35); ctx.lineTo(x - s * 0.2, y - s * 0.1); ctx.lineTo(x - s * 0.28, y - s * 0.05); ctx.closePath(); ctx.fill(); },
  star(ctx, x, y, s) { ctx.beginPath(); for (let i = 0; i < 10; i++) { const r = i % 2 ? s * 0.17 : s * 0.4; const a = -Math.PI / 2 + i * Math.PI / 5; ctx.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r); } ctx.closePath(); ctx.fill(); },
  heart(ctx, x, y, s) { ctx.beginPath(); ctx.moveTo(x, y + s * 0.32); ctx.bezierCurveTo(x - s * 0.55, y - s * 0.05, x - s * 0.25, y - s * 0.45, x, y - s * 0.15); ctx.bezierCurveTo(x + s * 0.25, y - s * 0.45, x + s * 0.55, y - s * 0.05, x, y + s * 0.32); ctx.fill(); },
  book(ctx, x, y, s) { ctx.fillRect(x - s * 0.38, y - s * 0.28, s * 0.34, s * 0.56); ctx.fillRect(x + s * 0.04, y - s * 0.28, s * 0.34, s * 0.56); },
  flower(ctx, x, y, s) { for (let i = 0; i < 6; i++) { const a = i * Math.PI / 3; ctx.beginPath(); ctx.arc(x + Math.cos(a) * s * 0.2, y + Math.sin(a) * s * 0.2, s * 0.14, 0, 7); ctx.fill(); } },
};
export const ICON_NAMES = Object.keys(ICONS);

export function kit(style) {
  const P = style.palette;

  // A box with its base at (x, y, z): the unit every piece is made of, finished in the theme's look.
  function block(w, h, d, color, kind = 'wall', at = [0, 0, 0], faces = null) {
    const material = faces ?? style.material(color, kind, w, h, d);
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material);
    mesh.position.set(at[0], at[1] + h / 2, at[2]);
    mesh.castShadow = style.shadows;
    mesh.receiveShadow = style.shadows;
    mesh.userData.material = kind;
    return style.finish(mesh, color, kind);
  }

  // A board with words on it, lit like the rest of the scene and seen in perspective: the way
  // every word gets into a world. width x height in units; the text is made as large as it fits.
  function signText(text, { width = 4, height = 0.9, background = P.sign, color = P.signText, border = null, lit = style.signGlow, padding = 0.12 } = {}) {
    const px = 1024;
    const tall = Math.max(64, Math.round((px * height) / width));
    const texture = canvasTexture(px, tall, (ctx, w, h) => {
      ctx.fillStyle = css(background);
      ctx.fillRect(0, 0, w, h);
      if (border) {
        ctx.strokeStyle = css(border);
        ctx.lineWidth = h * 0.08;
        ctx.strokeRect(h * 0.04, h * 0.04, w - h * 0.08, h - h * 0.08);
      }
      const pad = h * padding * 2.2;
      drawFitted(ctx, text, pad, pad * 0.6, w - pad * 2, h - pad * 1.2, { color: css(color), glow: style.night ? css(color) : null });
    });
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), style.signMaterial(texture, lit));
    mesh.userData.text = text;
    return mesh;
  }

  function iconSign(icon, { width = 3, height = 0.8, background = P.sign, color = P.signText } = {}) {
    const texture = canvasTexture(512, Math.round((512 * height) / width), (ctx, w, h) => {
      ctx.fillStyle = css(background);
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = css(color);
      ctx.strokeStyle = css(color);
      (ICONS[icon] ?? ICONS.star)(ctx, w / 2, h / 2, h * 0.8);
    });
    return new THREE.Mesh(new THREE.PlaneGeometry(width, height), style.signMaterial(texture, style.signGlow));
  }

  // The windows of upper floors, drawn once on a texture (cheap: one face, not a box per window).
  function facadeTexture(wall, floors, columns, seed) {
    const r = rng(seed);
    return canvasTexture(64 * columns, 96 * floors, (ctx, w, h) => {
      ctx.fillStyle = css(wall);
      ctx.fillRect(0, 0, w, h);
      for (let f = 0; f < floors; f++) {
        for (let c = 0; c < columns; c++) {
          const lit = style.night ? r() < 0.55 : r() < 0.15;
          ctx.fillStyle = lit ? css(P.windowLit) : css(P.windowDark);
          ctx.fillRect(c * 64 + 14, f * 96 + 22, 36, 52);
          ctx.fillStyle = css(P.trim);
          ctx.fillRect(c * 64 + 10, f * 96 + 74, 44, 6);
        }
      }
    });
  }

  // Floors above a shop: a box whose front carries a grid of windows.
  function upperFloors(width, floors, depth, wall, seed) {
    const h = floors * 3;
    const front = facadeTexture(wall, floors, Math.max(2, Math.round(width / 1.8)), seed);
    const plain = style.material(wall, 'wall', width, h, depth);
    const faced = style.facadeMaterial(front);
    return block(width, h, depth, wall, 'wall', [0, 0, -depth / 2], [plain, plain, plain, plain, faced, plain]);
  }

  // A shop's ground floor: a front with a big window (things on show behind it), a door that
  // opens onto a lit room, a sign board above, an awning. Its front faces +z; the room is behind.
  // sign: the exact words for its board, or icon: a picture instead (for shops with no name).
  function shopFront({
    width = 6, height = 4, depth = 6, wall = P.shopWalls[0], trim = P.trim, sign = null, icon = null,
    signColor = P.sign, signTextColor = P.signText, awning = null, floors = 2, upper = null, door = 'right', display = 'goods', seed = 1,
  } = {}) {
    const group = new THREE.Group();
    const m = 0.45;
    const dw = 1.3;
    const top = 2.6;
    const doorX = door === 'left' ? -width / 2 + m + dw / 2 : width / 2 - m - dw / 2;
    const winL = door === 'left' ? doorX + dw / 2 + m : -width / 2 + m;
    const winR = door === 'left' ? width / 2 - m : doorX - dw / 2 - m;
    const t = 0.3;

    // the front, built round its two openings
    const panel = (x0, x1, y0, y1, color = wall, kind = 'wall') => {
      if (x1 - x0 > 0.01 && y1 - y0 > 0.01) group.add(block(x1 - x0, y1 - y0, t, color, kind, [(x0 + x1) / 2, y0, -t / 2]));
    };
    const doorL = doorX - dw / 2;
    const doorR = doorX + dw / 2;
    panel(-width / 2, Math.min(winL, doorL), 0, height);
    panel(Math.max(winR, doorR), width / 2, 0, height);
    panel(Math.min(winR, doorR), Math.max(winL, doorL), 0, height);
    panel(winL, winR, 0, 0.55, trim, 'trim');
    panel(-width / 2 + 0.01, width / 2 - 0.01, top, height);

    // the window: glass, a frame, and the room's things just behind it
    const glass = new THREE.Mesh(new THREE.PlaneGeometry(winR - winL, top - 0.55), style.glass());
    glass.position.set((winL + winR) / 2, (top + 0.55) / 2, -0.12);
    group.add(glass);
    group.add(block(winR - winL + 0.1, 0.1, 0.12, trim, 'trim', [(winL + winR) / 2, top - 0.1, 0]));

    // the room behind: floor, walls and a warm back wall, so a look through the window or the
    // door finds a place, not a void
    const room = new THREE.Group();
    const inner = style.roomMaterial(P.interior);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(width - 0.2, depth), style.roomMaterial(P.interiorFloor));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(0, 0.01, -depth / 2);
    room.add(floor);
    const back = new THREE.Mesh(new THREE.PlaneGeometry(width - 0.2, height), inner);
    back.position.set(0, height / 2, -depth + 0.05);
    room.add(back);
    for (const side of [-1, 1]) {
      const wallSide = new THREE.Mesh(new THREE.PlaneGeometry(depth, height), inner);
      wallSide.rotation.y = -side * Math.PI / 2;
      wallSide.position.set(side * (width / 2 - 0.12), height / 2, -depth / 2);
      room.add(wallSide);
    }
    const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(width - 0.2, depth), inner);
    ceiling.rotation.x = Math.PI / 2;
    ceiling.position.set(0, height - 0.05, -depth / 2);
    room.add(ceiling);
    // the room glows on its own (no light of its own: a light per shop would slow every frame)
    const glow = new THREE.Mesh(new THREE.PlaneGeometry(width * 0.5, 0.12), new THREE.MeshBasicMaterial({ color: P.lampLight, toneMapped: false }));
    glow.rotation.x = Math.PI / 2;
    glow.position.set(0, height - 0.07, -depth / 2);
    room.add(glow);
    group.add(room);

    // things on show, seeded so every shop differs
    const r = rng(seed * 97 + 3);
    if (display === 'goods') {
      const shelf = block(winR - winL - 0.2, 0.08, 0.5, trim, 'trim', [(winL + winR) / 2, 1.25, -0.6]);
      group.add(shelf);
      const n = Math.max(2, Math.floor((winR - winL) / 0.7));
      for (let i = 0; i < n; i++) {
        const x = winL + 0.35 + (i * (winR - winL - 0.7)) / Math.max(1, n - 1);
        const h = 0.3 + r() * 0.35;
        group.add(block(0.32, h, 0.32, P.goods[Math.floor(r() * P.goods.length)], 'goods', [x, 1.33, -0.6]));
        group.add(block(0.4, 0.5 + r() * 0.4, 0.4, P.goods[Math.floor(r() * P.goods.length)], 'goods', [x, 0.56, -0.7]));
      }
    } else if (typeof display === 'function') {
      display(group, { left: winL, right: winR, bottom: 0.55, top, depth });
    }

    // the door, on a hinge: open(0..1) swings it into the room
    const hinge = new THREE.Group();
    hinge.position.set(doorL, 0, -0.08);
    const leaf = block(dw, top - 0.02, 0.08, P.door, 'trim', [dw / 2, 0, 0]);
    hinge.add(leaf);
    const pane = new THREE.Mesh(new THREE.PlaneGeometry(dw * 0.6, 1.2), style.glass());
    pane.position.set(dw / 2, 1.6, 0.05);
    hinge.add(pane);
    const handle = block(0.06, 0.3, 0.1, P.handle, 'metal', [dw - 0.18, 1.0, 0.08]);
    hinge.add(handle);
    group.add(hinge);

    // sign board above the opening, and an awning over the window
    const board = block(width - 0.6, 0.95, 0.16, signColor, 'trim', [0, top + 0.25, 0.08]);
    group.add(board);
    let face = null;
    if (sign) face = signText(sign, { width: width - 0.8, height: 0.8, background: signColor, color: signTextColor });
    else face = iconSign(icon ?? ICON_NAMES[seed % ICON_NAMES.length], { width: Math.min(2.2, width - 0.8), height: 0.8, background: signColor, color: signTextColor });
    face.position.set(0, top + 0.25 + 0.475, 0.17);
    group.add(face);
    if (awning) {
      const a = block(winR - winL + 0.2, 0.12, 1.1, awning, 'awning', [(winL + winR) / 2, top - 0.05, 0.55]);
      a.rotation.x = 0.25;
      group.add(a);
    }

    if (floors > 0) {
      const body = upperFloors(width, floors, depth, upper ?? wall, seed);
      body.position.y += height;
      group.add(body);
      group.add(block(width + 0.2, 0.25, depth + 0.2, trim, 'trim', [0, height + floors * 3, -depth / 2]));
    }

    group.userData = {
      kind: 'shopFront', width, height, depth, sign,
      // where to stand in front of the door, and a point inside the room past it (local)
      entrance: new THREE.Vector3(doorX, 0, 1.4),
      threshold: new THREE.Vector3(doorX, 0, 0),
      inside: new THREE.Vector3(doorX * 0.4, 0, -depth * 0.55),
      signCenter: new THREE.Vector3(0, top + 0.72, 0.2),
      windowCenter: new THREE.Vector3((winL + winR) / 2, 1.5, 0),
      open(amount) { hinge.rotation.y = clamp01(amount) * 1.45; },
    };
    group.userData.at = (name) => { group.updateMatrixWorld(true); return group.localToWorld(group.userData[name].clone()); };
    return group;
  }

  // A plain building (no shop), for filling a street or a skyline.
  function building({ width = 6, floors = 4, depth = 6, wall = P.shopWalls[1], seed = 2 } = {}) {
    const group = new THREE.Group();
    group.add(upperFloors(width, floors, depth, wall, seed));
    group.add(block(width + 0.2, 0.25, depth + 0.2, P.trim, 'trim', [0, floors * 3, -depth / 2]));
    group.userData = { kind: 'building', width, height: floors * 3, depth };
    return group;
  }

  function tree({ height = 3.2, color = P.leaves } = {}) {
    const group = new THREE.Group();
    group.add(block(0.25, height * 0.45, 0.25, P.trunk, 'wood'));
    group.add(block(1.4, 1.3, 1.4, color, 'leaves', [0, height * 0.45, 0]));
    group.add(block(0.9, 0.8, 0.9, color, 'leaves', [0, height * 0.45 + 1.3, 0]));
    return group;
  }

  function lampPost({ height = 4 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.14, height, 0.14, P.metal, 'metal'));
    group.add(block(0.8, 0.12, 0.14, P.metal, 'metal', [0.35, height - 0.12, 0]));
    const bulb = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.16, 0.32), new THREE.MeshBasicMaterial({ color: P.lampLight, toneMapped: false }));
    bulb.position.set(0.65, height - 0.2, 0);
    group.add(bulb);
    return group;
  }

  // The road, pavements with a kerb on both sides, lane marks and the ground around them. It runs
  // from z = +ahead down to z = -length.
  function street({ length = 60, roadWidth = 6, sidewalk = 3, ahead = 15 } = {}) {
    const group = new THREE.Group();
    const span = length + ahead;
    const mid = (ahead - length) / 2;
    group.add(style.ground(400, 400));
    group.add(block(roadWidth, 0.02, span, P.road, 'road', [0, -0.02, mid]));
    for (const side of [-1, 1]) {
      group.add(block(sidewalk, 0.18, span, P.sidewalk, 'sidewalk', [side * (roadWidth / 2 + sidewalk / 2), 0, mid]));
      group.add(block(0.2, 0.2, span, P.curb, 'trim', [side * (roadWidth / 2 + 0.1), 0, mid]));
    }
    for (let z = ahead - 2; z > -length; z -= 4) group.add(block(0.18, 0.03, 1.8, P.line, 'line', [0, 0, z]));
    group.userData = { kind: 'street', roadWidth, sidewalk, length, ahead, walkX: roadWidth / 2 + sidewalk / 2, frontX: roadWidth / 2 + sidewalk };
    return group;
  }

  // A whole shopping street: the road, a row of shops on each side (every one with a window to
  // look into), trees and lamps. shops: the shops the storyboard names --
  //   [{ sign: 'Soullens Studios', side: 'left', at: -24, signColor, wall, awning }] --
  // placed with their middle at z = at; every other front is a shop with a picture on its sign.
  // Returns { group, street, shops: [...named shop groups in order], fronts: [...all fronts] }.
  function shoppingStreet({ length = 60, roadWidth = 6, sidewalk = 3, shops = [], seed = 3, ahead = 15, trees = true } = {}) {
    const group = new THREE.Group();
    const road = street({ length, roadWidth, sidewalk, ahead });
    group.add(road);
    const r = rng(seed);
    const named = [];
    const fronts = [];
    for (const side of [-1, 1]) {
      const sideName = side < 0 ? 'left' : 'right';
      const wanted = shops.filter((s) => (s.side ?? 'left') === sideName).sort((a, b) => b.at - a.at);
      let z = ahead;
      let k = 0;
      while (z > -length - 8) {
        let width = 5.5 + Math.floor(r() * 3);
        let spec = null;
        const next = wanted[0];
        if (next && z - width <= next.at + (next.width ?? 7) / 2) {
          // close the gap so the named shop is centred on its spot
          spec = wanted.shift();
          width = spec.width ?? 7;
          const gap = z - (spec.at + width / 2);
          if (gap > 2.5) {
            const filler = shopFront({ width: gap, wall: P.shopWalls[(k + 1) % P.shopWalls.length], floors: 1 + Math.floor(r() * 3), seed: seed * 13 + k, door: r() < 0.5 ? 'left' : 'right', signColor: P.signs[k % P.signs.length] });
            place(filler, side, z - gap / 2);
            fronts.push(filler);
            k++;
          }
          z = spec.at + width / 2;
        }
        const front = shopFront({
          width,
          wall: spec?.wall ?? P.shopWalls[k % P.shopWalls.length],
          floors: spec?.floors ?? 1 + Math.floor(r() * 3),
          sign: spec?.sign ?? null,
          icon: spec?.icon ?? null,
          signColor: spec?.signColor ?? P.signs[k % P.signs.length],
          signTextColor: spec?.signTextColor ?? P.signText,
          awning: spec?.awning ?? (r() < 0.5 ? P.awnings[k % P.awnings.length] : null),
          door: spec?.door ?? (r() < 0.5 ? 'left' : 'right'),
          seed: seed * 13 + k,
        });
        place(front, side, z - width / 2);
        fronts.push(front);
        if (spec) named.push(front);
        z -= width;
        k++;
      }
      if (trees) {
        for (let tz = ahead - 4; tz > -length; tz -= 11) {
          // nothing stands in front of a named shop: it is where the story happens
          if (shops.some((s) => Math.abs(tz + side * 2.5 - s.at) < (s.width ?? 7) / 2 + 3)) continue;
          const item = (Math.round(tz) % 2 === 0) ? tree() : lampPost();
          item.position.set(side * (roadWidth / 2 + 0.6), 0.18, tz + side * 2.5);
          if (side > 0) item.rotation.y = Math.PI;
          group.add(item);
        }
      }
    }
    function place(front, side, z) {
      front.rotation.y = side < 0 ? Math.PI / 2 : -Math.PI / 2;
      front.position.set(side * road.userData.frontX, 0.18, z);
      group.add(front);
    }
    group.userData = { ...road.userData, kind: 'shoppingStreet' };
    return { group, street: road, shops: named, fronts };
  }

  const someone = (o) => person(style, o);
  const inside = interiorKit(style, { block, signText, person: someone });
  return { block, signText, iconSign, shopFront, building, tree, lampPost, street, shoppingStreet, person: someone, ...inside };
}

// ---------------------------------------------------------------------------------------------
// A person: a figure on joints -- hips, knees, shoulders, elbows, a neck -- who can walk (with no
// foot sliding), stand, sit, talk (mouth, head and hands), listen and nod, laugh, wave, point,
// reach for things and hold them, type, and turn their head to look at something. Root at the
// feet, facing +z. Every frame starts from reset() and adds what the person is doing; the scene
// plan does this for you.

const REST_ARM = 0.07;

export function person(style, {
  skin = style.palette.skin, shirt = style.palette.shirt, pants = style.palette.pants, hair = style.palette.hair,
  shoes = style.palette.shoes, height = 1.75, headphones = null, seed = 1,
} = {}) {
  const s = height / 1.75;
  const root = new THREE.Group();
  const body = new THREE.Group();
  root.add(body);
  const part = (geometry, color, kind, x, y, z) => {
    const mesh = new THREE.Mesh(geometry, style.material(color, kind));
    mesh.position.set(x, y, z);
    mesh.castShadow = style.shadows;
    return style.finish(mesh, color, kind);
  };
  const round = style.rounded;
  const limb = (w, h, d) => (round ? new THREE.CapsuleGeometry(Math.min(w, d) / 2, Math.max(0.01, h - Math.min(w, d)), 4, 10) : new THREE.BoxGeometry(w, h, d));
  const joint = (parent, x, y, z = 0) => { const g = new THREE.Group(); g.position.set(x, y, z); parent.add(g); return g; };

  const hips = 0.92 * s;
  const thigh = 0.46 * s;
  const shin = 0.38 * s;
  const legs = [-1, 1].map((side) => {
    const hip = joint(body, side * 0.12 * s, hips);
    hip.add(part(limb(0.2 * s, thigh + 0.06 * s, 0.22 * s), pants, 'cloth', 0, -thigh / 2, 0));
    const knee = joint(hip, 0, -thigh);
    knee.add(part(limb(0.18 * s, shin + 0.04 * s, 0.2 * s), pants, 'cloth', 0, -shin / 2, 0));
    knee.add(part(new THREE.BoxGeometry(0.22 * s, 0.1 * s, 0.32 * s), shoes, 'shoe', 0, -shin - 0.03 * s, 0.05 * s));
    return { hip, knee };
  });
  const torso = joint(body, 0, hips);
  torso.add(part(round ? new THREE.CapsuleGeometry(0.2 * s, 0.32 * s, 4, 12) : new THREE.BoxGeometry(0.5 * s, 0.62 * s, 0.28 * s), shirt, 'cloth', 0, 0.3 * s, 0));
  const upper = 0.28 * s;
  const fore = 0.26 * s;
  const arms = [-1, 1].map((side) => {
    const shoulder = joint(torso, side * 0.32 * s, 0.56 * s);
    shoulder.add(part(limb(0.15 * s, upper + 0.06 * s, 0.15 * s), shirt, 'cloth', 0, -upper / 2, 0));
    const elbow = joint(shoulder, 0, -upper);
    elbow.add(part(limb(0.13 * s, fore + 0.04 * s, 0.13 * s), shirt, 'cloth', 0, -fore / 2, 0));
    const hand = joint(elbow, 0, -fore - 0.04 * s);
    hand.add(part(round ? new THREE.SphereGeometry(0.075 * s, 10, 8) : new THREE.BoxGeometry(0.13 * s, 0.13 * s, 0.13 * s), skin, 'skin', 0, 0, 0));
    return { shoulder, elbow, hand, side };
  });
  const neck = joint(torso, 0, 0.66 * s);
  const headSize = round ? 0.25 * s : 0.2 * s;
  neck.add(part(round ? new THREE.SphereGeometry(headSize, 20, 16) : new THREE.CylinderGeometry(headSize, headSize, 0.36 * s, 20), skin, 'skin', 0, round ? 0.26 * s : 0.2 * s, 0));
  neck.add(part(
    round ? new THREE.SphereGeometry(headSize * 1.06, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.55) : new THREE.CylinderGeometry(headSize * 1.06, headSize * 1.06, 0.12 * s, 20),
    hair, 'hair', 0, round ? 0.28 * s : 0.36 * s, round ? -0.02 * s : 0,
  ));
  if (headphones) {
    const band = part(new THREE.TorusGeometry(headSize * 1.12, 0.025 * s, 6, 16, Math.PI), headphones, 'metal', 0, round ? 0.27 * s : 0.22 * s, 0);
    neck.add(band);
    for (const side of [-1, 1]) neck.add(part(new THREE.CylinderGeometry(0.07 * s, 0.07 * s, 0.06 * s, 12).rotateZ(Math.PI / 2), headphones, 'metal', side * headSize * 1.1, round ? 0.25 * s : 0.2 * s, 0));
  }
  // the face: eyes and a mouth drawn on a plane at the front of the head, one picture per expression
  const faces = faceTextures(style);
  const faceMaterial = new THREE.MeshBasicMaterial({ map: faces.smile, transparent: true, depthWrite: false });
  const face = new THREE.Mesh(new THREE.PlaneGeometry(headSize * 1.3, headSize * 0.9), faceMaterial);
  face.position.set(0, round ? 0.24 * s : 0.2 * s, headSize + 0.005);
  neck.add(face);

  const wave = (t, k) => Math.sin(t * k + seed * 1.7);
  const setFace = (name) => { if (faceMaterial.map !== faces[name]) { faceMaterial.map = faces[name]; faceMaterial.needsUpdate = true; } };
  const blinking = (t) => ((t + seed * 0.37) % 3.1) < 0.12;
  // aims an arm (from its shoulder) at a world point, elbow slightly bent, by amount 0..1
  const aimArm = (arm, point, amount, bend = 0.15) => {
    root.updateMatrixWorld(true);
    const local = torso.worldToLocal(vec(point)).sub(arm.shoulder.position);
    const want = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, -1, 0), local.normalize());
    arm.shoulder.quaternion.slerp(want, clamp01(amount));
    arm.elbow.rotation.x = -bend * clamp01(amount);
  };
  const ud = {
    kind: 'person',
    height,
    seated: 0,
    // every joint back to standing still, arms down, smiling
    reset() {
      body.position.set(0, 0, 0);
      torso.rotation.set(0, 0, 0);
      neck.rotation.set(0, 0, 0);
      for (const leg of legs) { leg.hip.rotation.set(0, 0, 0); leg.knee.rotation.set(0, 0, 0); }
      for (const arm of arms) {
        arm.shoulder.rotation.set(0, 0, arm.side * REST_ARM);
        arm.elbow.rotation.set(-0.12, 0, 0);
      }
      ud.seated = 0;
      setFace('smile');
    },
    // a walk: phase in radians, amount 0 (standing) .. 1 (full stride)
    pose(phase, amount = 1) {
      const swing = Math.sin(phase) * 0.55 * amount;
      legs[0].hip.rotation.x = swing;
      legs[1].hip.rotation.x = -swing;
      legs[0].knee.rotation.x = Math.max(0, -Math.cos(phase)) * 0.5 * amount;
      legs[1].knee.rotation.x = Math.max(0, Math.cos(phase)) * 0.5 * amount;
      arms[0].shoulder.rotation.x = -swing * 0.8;
      arms[1].shoulder.rotation.x = swing * 0.8;
      arms[0].elbow.rotation.x = -0.12 - 0.25 * amount;
      arms[1].elbow.rotation.x = -0.12 - 0.25 * amount;
      body.position.y = Math.abs(Math.cos(phase)) * 0.04 * s * amount;
    },
    // sitting on a seat `seatHeight` high (0 standing .. 1 seated); the root stays where the hips are
    sit(amount = 1, seatHeight = 0.47) {
      const k = THREE.MathUtils.smootherstep(clamp01(amount), 0, 1);
      ud.seated = k;
      body.position.y = (seatHeight + 0.06 * s - hips) * k;
      for (const leg of legs) {
        leg.hip.rotation.x = -Math.PI / 2 * k;
        leg.knee.rotation.x = Math.PI / 2 * k;
      }
      torso.rotation.x = 0.05 * k;
    },
    // hands resting in front, as on a table or a lap
    restHands(amount = 1) {
      const k = clamp01(amount);
      for (const arm of arms) {
        arm.shoulder.rotation.x = -0.75 * k;
        arm.shoulder.rotation.z = arm.side * (REST_ARM + 0.1 * k);
        arm.elbow.rotation.x = -0.12 - 0.85 * k;
      }
    },
    // talking: the mouth opens and closes in syllables, the head moves, and the hands make the
    // gestures people make when they explain something. energy 0..1.
    talk(t, energy = 1) {
      const e = clamp01(energy);
      const syllable = Math.max(0, Math.sin(t * 13 + seed) * Math.sin(t * 5.3 + seed * 2));
      setFace(blinking(t) ? 'blink' : syllable > 0.25 ? 'open' : 'smile');
      neck.rotation.x += wave(t, 3.1) * 0.08 * e;
      neck.rotation.z += wave(t, 1.7) * 0.06 * e;
      torso.rotation.x += 0.05 * e + wave(t, 1.3) * 0.03 * e;
      torso.rotation.y += wave(t, 0.9) * 0.08 * e;
      // beats: one hand, then the other, then both, rising and opening on the stressed words
      const beat = (t * 0.9 + seed) % 3;
      const lift = (k) => Math.max(0, Math.sin(t * 4.2 + k)) * e;
      arms.forEach((arm, i) => {
        const active = beat < 1 ? i === 1 : beat < 2 ? i === 0 : true;
        const g = active ? 0.55 + 0.45 * lift(i * 1.9) : 0.15;
        arm.shoulder.rotation.x = -0.55 - 0.5 * g;
        arm.shoulder.rotation.z = arm.side * (REST_ARM + 0.25 * g + 0.15 * Math.max(0, wave(t, 2.3 + i)) * g);
        arm.elbow.rotation.x = -0.9 - 0.6 * g;
        arm.elbow.rotation.y = arm.side * 0.35 * g;
      });
    },
    // listening: still and attentive, a small nod now and then, mouth closed
    listen(t, amount = 1) {
      setFace(blinking(t) ? 'blink' : 'smile');
      const nodding = Math.max(0, Math.sin(t * 0.8 + seed * 3)) ** 6;
      neck.rotation.x += Math.sin(t * 9) * 0.1 * nodding * amount + 0.05 * amount;
      neck.rotation.z += 0.07 * amount * Math.sin(seed);
    },
    nod(t, amount = 1) { neck.rotation.x += Math.max(0, Math.sin(t * 8)) * 0.22 * clamp01(amount); },
    laugh(t, amount = 1) {
      const k = clamp01(amount);
      setFace('laugh');
      neck.rotation.x -= 0.25 * k;
      torso.rotation.x -= 0.08 * k;
      body.position.y += Math.abs(Math.sin(t * 14)) * 0.02 * s * k;
      for (const arm of arms) arm.shoulder.rotation.x += Math.sin(t * 14) * 0.05 * k;
    },
    wave(t, amount = 1) {
      const arm = arms[1];
      arm.shoulder.rotation.z = (2.6 + Math.sin(t * 9) * 0.35) * clamp01(amount);
      arm.shoulder.rotation.x = 0;
      arm.elbow.rotation.x = -0.3 * clamp01(amount);
    },
    // an arm pointing at a world point ('right' or 'left' hand)
    point(point, amount = 1, hand = 'right') { aimArm(arms[hand === 'left' ? 0 : 1], point, amount, 0.05); },
    // a hand reaching for a world point (to take something, press a button)
    reach(point, amount = 1, hand = 'right') { aimArm(arms[hand === 'left' ? 0 : 1], point, amount, 0.35); },
    // carrying something in front at chest height
    carry(amount = 1) {
      const k = clamp01(amount);
      for (const arm of arms) {
        arm.shoulder.rotation.x = THREE.MathUtils.lerp(arm.shoulder.rotation.x, -0.55, k);
        arm.shoulder.rotation.z = arm.side * REST_ARM;
        arm.elbow.rotation.x = THREE.MathUtils.lerp(arm.elbow.rotation.x, -1.25, k);
      }
    },
    type(t, amount = 1) {
      ud.restHands(amount);
      arms.forEach((arm, i) => { arm.elbow.rotation.x += Math.max(0, Math.sin(t * 22 + i * 2)) * 0.12 * amount; });
      neck.rotation.x += 0.15 * amount;
    },
    // turn the head toward a world point (limited like a neck), by amount 0..1
    lookAt(point, amount = 1) {
      root.updateMatrixWorld(true);
      const local = root.worldToLocal(vec(point));
      const yaw = Math.atan2(local.x, local.z);
      const eye = (hips + 0.75 * s) + body.position.y;
      const pitch = Math.atan2(eye - local.y, Math.hypot(local.x, local.z));
      neck.rotation.y = THREE.MathUtils.clamp(yaw, -1.2, 1.2) * clamp01(amount);
      neck.rotation.x += THREE.MathUtils.clamp(pitch, -0.5, 0.6) * clamp01(amount) * 0.7;
    },
    // where the eyes are, in the world (for the camera)
    eyes() { root.updateMatrixWorld(true); return neck.localToWorld(new THREE.Vector3(0, headSize, headSize * 0.5)); },
    chest() { root.updateMatrixWorld(true); return torso.localToWorld(new THREE.Vector3(0, 0.35 * s, 0)); },
    hand(side = 'right') { return arms[side === 'left' ? 0 : 1].hand; },
    setFace,
    parts: { legL: legs[0].hip, legR: legs[1].hip, armL: arms[0].shoulder, armR: arms[1].shoulder, neck, torso, body },
  };
  root.userData = ud;
  ud.reset();
  return root;
}

const faceCache = new Map();
function faceTextures(style) {
  if (faceCache.has(style)) return faceCache.get(style);
  const ink = css(style.palette.eyes);
  const big = style.rounded;
  const draw = (mouth, eyes = 'open') => canvasTexture(128, 96, (ctx) => {
    ctx.fillStyle = ink;
    ctx.strokeStyle = ink;
    for (const x of [40, 88]) {
      if (eyes === 'closed') {
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.arc(x, 42, 8, 0.15 * Math.PI, 0.85 * Math.PI);
        ctx.stroke();
        continue;
      }
      ctx.beginPath();
      ctx.ellipse(x, 44, big ? 9 : 6, big ? 15 : 8, 0, 0, Math.PI * 2);
      ctx.fill();
      if (big) {
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(x + 3, 38, 4, 0, 7);
        ctx.fill();
        ctx.fillStyle = ink;
      }
    }
    ctx.lineWidth = 4;
    if (mouth === 'smile') {
      ctx.beginPath();
      ctx.arc(64, 62, 12, 0.25 * Math.PI, 0.75 * Math.PI);
      ctx.stroke();
    } else {
      const tall = mouth === 'laugh' ? 14 : 8;
      ctx.beginPath();
      ctx.ellipse(64, 72, mouth === 'laugh' ? 13 : 9, tall, 0, 0, Math.PI * 2);
      ctx.fill();
    }
  });
  const set = { smile: draw('smile'), open: draw('open'), laugh: draw('laugh', 'closed'), blink: draw('smile', 'closed') };
  faceCache.set(style, set);
  return set;
}

// ---------------------------------------------------------------------------------------------
// Moving through the world, as functions of time only (no clock, no state between frames).

// Walks a person along a path of points [[x, z], ...] at `speed` units a second from `start`,
// facing the way they go, legs in step with the ground (one stride ~ 1.3 units). Before `start`
// they stand at the first point; after the end they stand at the last. Returns where they are.
export function walkPath(who, t, points, { start = 0, speed = 1.3, stride = 1.3, y = 0.18 } = {}) {
  const pts = points.map(([x, z]) => new THREE.Vector2(x, z));
  const lengths = pts.slice(1).map((p, i) => p.distanceTo(pts[i]));
  const total = lengths.reduce((a, b) => a + b, 0);
  const walked = Math.min(total, Math.max(0, (t - start) * speed));
  let left = walked;
  let i = 0;
  while (i < lengths.length - 1 && left > lengths[i]) { left -= lengths[i]; i++; }
  const a = pts[i];
  const b = pts[i + 1] ?? pts[i];
  const u = lengths[i] ? left / lengths[i] : 0;
  const x = lerp(a.x, b.x, u);
  const z = lerp(a.y, b.y, u);
  who.position.set(x, y, z);
  // facing: the segment's direction, blended into the next one over the last half unit
  const dir = (p, q) => Math.atan2(q.x - p.x, q.y - p.y);
  let yaw = dir(a, b);
  if (pts[i + 2] && lengths[i] - left < 0.5) {
    const next = dir(b, pts[i + 2]);
    let d = next - yaw;
    d = Math.atan2(Math.sin(d), Math.cos(d));
    yaw += d * (1 - (lengths[i] - left) / 0.5) * 0.5;
  }
  if (i > 0 && left < 0.5) {
    const prev = dir(pts[i - 1], a);
    let d = prev - yaw;
    d = Math.atan2(Math.sin(d), Math.cos(d));
    yaw += d * (1 - left / 0.5) * 0.5;
  }
  who.rotation.y = yaw;
  const moving = walked > 0 && walked < total;
  const settle = moving ? 1 : 0;
  who.userData.pose?.((walked / stride) * Math.PI, settle);
  return { x, z, walked, total, done: walked >= total, yaw };
}

// Where a camera sits to follow someone: behind, above and a little to the side of them, looking
// ahead of them. Returns { position, target } to pass to aim() or to cameraPath as a key.
export function followPose(who, { back = 4.2, up = 2.4, side = 1.0, ahead = 3, lookUp = 1.4 } = {}) {
  const yaw = who.rotation.y;
  const fx = Math.sin(yaw);
  const fz = Math.cos(yaw);
  // their right hand: forward x up
  const rx = -Math.cos(yaw);
  const rz = Math.sin(yaw);
  const p = who.position;
  return {
    position: [p.x - fx * back + rx * side, p.y + up, p.z - fz * back + rz * side],
    target: [p.x + fx * ahead, p.y + lookUp, p.z + fz * ahead],
  };
}

export function aim(camera, { position, target }) {
  camera.position.copy(vec(position));
  camera.lookAt(vec(target));
}

// Moves the camera through keys [{ t, position, target }, ...], easing from each to the next.
// A key's position or target may be a function of t, to follow something that moves.
export function cameraPath(camera, t, keys, { ease = easeInOutCubic } = {}) {
  const at = (key, name) => (typeof key[name] === 'function' ? vec(key[name](t)) : vec(key[name]));
  let k = 0;
  while (k < keys.length - 1 && t >= keys[k + 1].t) k++;
  const a = keys[k];
  const b = keys[Math.min(k + 1, keys.length - 1)];
  const u = b === a ? 0 : ease(clamp01((t - a.t) / (b.t - a.t)));
  camera.position.copy(at(a, 'position').lerp(at(b, 'position'), u));
  camera.lookAt(at(a, 'target').lerp(at(b, 'target'), u));
  if (a.fov && b.fov) {
    camera.fov = lerp(a.fov, b.fov, u);
    camera.updateProjectionMatrix();
  }
}

// The last frames of a moment: 0 -> 1 over `duration` ending at `end`.
export const closing = (t, end, duration = 0.6) => clamp01((t - (end - duration)) / duration);
