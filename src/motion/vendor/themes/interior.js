// Ready-made indoor pieces: a room to stand in (never a box floating in the sky), furniture,
// things on desks and walls, a printer that prints, and whole sets -- a podcast studio, an
// office, a café -- with named places to sit, stand and walk to. Each theme binds them to its
// look, like the street pieces in world.js.
//
// Conventions: 1 unit is about a metre, the floor is y = 0. A room is centred on the origin: its
// back wall is at z = -depth/2, its open front at z = +depth/2 (the camera's side), left wall at
// x = -width/2. A piece's own front faces +z before it is placed.

import * as THREE from 'three';
import { clamp01, lerp, rng } from './common.js';
import { canvasTexture, css, drawFitted } from './world.js';

const V = (x, y, z) => new THREE.Vector3(x, y, z);

export function interiorKit(style, { block, signText, person }) {
  const P = style.palette;
  const wallColor = P.roomWall ?? P.interior;
  const floorColor = P.roomFloor ?? P.interiorFloor;
  const wood = P.furniture ?? P.trunk;
  const accent = P.accent ?? P.signs[0];
  const dark = P.metal;

  // nothing indoors throws the sun's shadow over the room
  const noShadow = (object) => { object.traverse((o) => { o.castShadow = false; }); return object; };
  const at = (object, x, y, z, yaw = 0) => { object.position.set(x, y, z); object.rotation.y = yaw; return object; };
  const glowMaterial = (color) => new THREE.MeshBasicMaterial({ color, toneMapped: false });

  // a picture on a canvas, as a plane: screens, windows, posters
  function picture(width, height, draw, { lit = 1, px = 512 } = {}) {
    const texture = canvasTexture(px, Math.max(32, Math.round((px * height) / width)), draw);
    return new THREE.Mesh(new THREE.PlaneGeometry(width, height), style.signMaterial(texture, lit));
  }

  // ---- the room ---------------------------------------------------------------------------

  // A room seen from its open front: floor, three walls, ceiling with lights, a skirting board.
  // userData.mount(object, wall, x, y) hangs something on 'back', 'left' or 'right' (x runs along
  // the wall from its left end as you face it; y is the height), and bounds keeps the camera in.
  function room({ width = 9, depth = 8, height = 3.2, wall = wallColor, floor = floorColor, trim = P.trim, lights = true, window: win = 'left' } = {}) {
    const group = new THREE.Group();
    const t = 0.2;
    group.add(block(width + t * 2, 0.1, depth, floor, 'floor', [0, -0.1, 0]));
    group.add(block(width + t * 2, height, t, wall, 'wall', [0, 0, -depth / 2 - t / 2]));
    for (const side of [-1, 1]) group.add(block(t, height, depth, wall, 'wall', [side * (width / 2 + t / 2), 0, 0]));
    const ceiling = block(width + t * 2, t, depth, wall, 'wall', [0, height, 0]);
    group.add(ceiling);
    // skirting boards
    group.add(block(width, 0.12, 0.04, trim, 'trim', [0, 0, -depth / 2 + 0.02]));
    for (const side of [-1, 1]) group.add(block(0.04, 0.12, depth, trim, 'trim', [side * (width / 2 - 0.02), 0, 0]));
    if (lights) {
      for (const x of [-width / 4, width / 4]) {
        for (const z of [-depth / 4, depth / 6]) {
          const panel = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.04, 0.6), glowMaterial(P.lampLight));
          panel.position.set(x, height - 0.02, z);
          group.add(panel);
        }
      }
    }
    const mount = (object, side, x, y, out = 0.02) => {
      if (side === 'back') at(object, -width / 2 + x, y, -depth / 2 + out, 0);
      else if (side === 'left') at(object, -width / 2 + out, y, depth / 2 - x, Math.PI / 2);
      else at(object, width / 2 - out, y, -depth / 2 + x, -Math.PI / 2);
      group.add(object);
      return object;
    };
    if (win) mount(windowPane({ width: Math.min(3, depth * 0.4), height: 1.6 }), win, depth * 0.3, 1.0, 0.01);
    noShadow(group);
    group.userData = {
      kind: 'room', width, depth, height, mount,
      bounds: { minX: -width / 2 + 0.3, maxX: width / 2 - 0.3, minZ: -depth / 2 + 0.3, maxZ: depth / 2 - 0.1, minY: 0.4, maxY: height - 0.3 },
    };
    return group;
  }

  // A window in a wall: frame, sill, and the outside -- sky and a skyline (lit windows at night).
  function windowPane({ width = 2.4, height = 1.6 } = {}) {
    const group = new THREE.Group();
    const view = picture(width, height, (ctx, w, h) => {
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, style.night ? '#120428' : '#7ec8ff');
      g.addColorStop(1, style.night ? '#5a1a7a' : '#d9f1ff');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
      const r = rng(7);
      for (let x = 0; x < w; x += w / 9) {
        const bh = h * (0.25 + r() * 0.35);
        ctx.fillStyle = style.night ? '#1a0a33' : '#9fb6cc';
        ctx.fillRect(x, h - bh, w / 9 - 4, bh);
        ctx.fillStyle = style.night ? '#ff8ae8' : '#e8f4ff';
        for (let y = h - bh + 8; y < h - 8; y += 14) if (r() < (style.night ? 0.5 : 0.3)) ctx.fillRect(x + 6, y, 6, 6);
      }
    }, { lit: style.night ? 1 : 0.6 });
    view.position.z = 0.005;
    group.add(view);
    const frame = P.trim;
    group.add(block(width + 0.16, 0.08, 0.08, frame, 'trim', [0, height / 2, 0.04]));
    group.add(block(width + 0.3, 0.08, 0.2, frame, 'trim', [0, -height / 2 - 0.08, 0.08]));
    for (const x of [-width / 2, 0, width / 2]) group.add(block(0.08, height, 0.08, frame, 'trim', [x, -height / 2, 0.04]));
    group.position.y = height / 2;
    const holder = new THREE.Group();
    holder.add(group);
    return holder;
  }

  // ---- furniture --------------------------------------------------------------------------

  function table({ width = 2.2, depth = 1.0, height = 0.75, color = wood, round = false, legs = dark } = {}) {
    const group = new THREE.Group();
    if (round) {
      const top = new THREE.Mesh(new THREE.CylinderGeometry(width / 2, width / 2, 0.06, 32), style.material(color, 'wood'));
      top.position.y = height - 0.03;
      group.add(style.finish(top, color, 'wood'));
      group.add(block(0.12, height - 0.06, 0.12, legs, 'metal', [0, 0, 0]));
      group.add(block(width * 0.4, 0.04, width * 0.4, legs, 'metal', [0, 0, 0]));
    } else {
      group.add(block(width, 0.06, depth, color, 'wood', [0, height - 0.06, 0]));
      for (const x of [-1, 1]) for (const z of [-1, 1]) group.add(block(0.07, height - 0.06, 0.07, legs, 'metal', [x * (width / 2 - 0.1), 0, z * (depth / 2 - 0.1)]));
    }
    group.userData = { kind: 'table', top: height, width, depth };
    return group;
  }

  // a chair; userData.seat is where a sitting person's root goes (facing the chair's front, +z)
  function chair({ color = accent, frame = dark, back = true, office = true, height = 0.47 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.5, 0.08, 0.5, color, 'cloth', [0, height - 0.08, 0]));
    if (back) group.add(block(0.5, 0.55, 0.07, color, 'cloth', [0, height, -0.24]));
    if (office) {
      group.add(block(0.07, height - 0.08, 0.07, frame, 'metal', [0, 0, 0]));
      group.add(block(0.55, 0.05, 0.08, frame, 'metal', [0, 0, 0]));
      group.add(block(0.08, 0.05, 0.55, frame, 'metal', [0, 0, 0]));
    } else {
      for (const x of [-1, 1]) for (const z of [-1, 1]) group.add(block(0.05, height - 0.08, 0.05, frame, 'metal', [x * 0.21, 0, z * 0.21]));
    }
    group.userData = { kind: 'chair', seatHeight: height, seat: V(0, 0, -0.05) };
    return group;
  }

  function stool({ color = accent, height = 0.72 } = {}) {
    const group = chair({ color, back: false, office: false, height });
    group.userData.kind = 'stool';
    return group;
  }

  function sofa({ width = 2.2, color = accent } = {}) {
    const group = new THREE.Group();
    group.add(block(width, 0.42, 0.85, color, 'cloth', [0, 0, 0]));
    group.add(block(width, 0.5, 0.22, color, 'cloth', [0, 0.42, -0.32]));
    for (const side of [-1, 1]) group.add(block(0.2, 0.25, 0.85, color, 'cloth', [side * (width / 2 - 0.1), 0.42, 0]));
    group.userData = { kind: 'sofa', seatHeight: 0.44, seats: [-0.45, 0.45].map((x) => V(x * width / 2.2, 0, -0.08)) };
    return group;
  }

  function desk({ width = 1.6, depth = 0.75, color = wood } = {}) {
    const group = table({ width, depth, color });
    group.add(block(0.04, 0.5, depth - 0.1, color, 'wood', [width / 2 - 0.12, 0, 0]));
    group.userData.kind = 'desk';
    return group;
  }

  function counter({ width = 3.2, depth = 0.7, height = 1.05, color = wood, top = P.trim } = {}) {
    const group = new THREE.Group();
    group.add(block(width, height - 0.06, depth, color, 'wood', [0, 0, 0]));
    group.add(block(width + 0.1, 0.06, depth + 0.1, top, 'trim', [0, height - 0.06, 0]));
    group.userData = { kind: 'counter', top: height, width };
    return group;
  }

  function shelf({ width = 1.6, height = 1.9, color = wood, seed = 4 } = {}) {
    const group = new THREE.Group();
    const r = rng(seed);
    for (const side of [-1, 1]) group.add(block(0.05, height, 0.35, color, 'wood', [side * width / 2, 0, 0]));
    for (let level = 0; level < 4; level++) {
      const y = 0.1 + level * (height - 0.2) / 3;
      group.add(block(width, 0.04, 0.35, color, 'wood', [0, y, 0]));
      if (level === 3) continue;
      let x = -width / 2 + 0.1;
      while (x < width / 2 - 0.15) {
        const w = 0.05 + r() * 0.06;
        const h = 0.2 + r() * 0.15;
        if (r() < 0.8) group.add(block(w, h, 0.22, P.goods[Math.floor(r() * P.goods.length)], 'goods', [x + w / 2, y + 0.04, 0]));
        x += w + 0.01 + (r() < 0.15 ? 0.2 : 0);
      }
    }
    group.userData = { kind: 'shelf' };
    return group;
  }

  function plant({ height = 1.1, pot = P.trim, leaves = P.leaves } = {}) {
    const group = new THREE.Group();
    group.add(block(0.35, 0.35, 0.35, pot, 'trim', [0, 0, 0]));
    group.add(block(0.5, height * 0.4, 0.5, leaves, 'leaves', [0, 0.35, 0]));
    group.add(block(0.32, height * 0.3, 0.32, leaves, 'leaves', [0.05, 0.35 + height * 0.4, -0.03]));
    group.userData = { kind: 'plant' };
    return group;
  }

  function floorLamp({ height = 1.6 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.35, 0.04, 0.35, dark, 'metal', [0, 0, 0]));
    group.add(block(0.04, height, 0.04, dark, 'metal', [0, 0, 0]));
    const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.25, 0.3, 16, 1, true), glowMaterial(P.lampLight));
    shade.position.y = height;
    group.add(shade);
    group.userData = { kind: 'lamp' };
    return group;
  }

  function pendantLight({ drop = 0.8 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.02, drop, 0.02, dark, 'metal', [0, -drop, 0]));
    const shade = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.22, 16, 1, true), style.material(accent, 'metal'));
    shade.position.y = -drop - 0.05;
    group.add(shade);
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.08, 10, 8), glowMaterial(P.lampLight));
    bulb.position.y = -drop - 0.14;
    group.add(bulb);
    group.userData = { kind: 'pendant' };
    return group;
  }

  function rug({ width = 3.2, depth = 2.2, color = accent } = {}) {
    const mesh = block(width, 0.02, depth, color, 'cloth', [0, 0, 0]);
    mesh.userData = { kind: 'rug' };
    return mesh;
  }

  // ---- things on desks and walls ----------------------------------------------------------

  // what a screen shows: a waveform (audio), a chart, lines of code or text, or exact words
  function screenPicture(content, width, height, seed = 1) {
    const r = rng(seed);
    const fg = style.night ? '#00f0ff' : '#35d07f';
    return picture(width, height, (ctx, w, h) => {
      ctx.fillStyle = style.night ? '#07010f' : '#10151f';
      ctx.fillRect(0, 0, w, h);
      if (content === 'waveform') {
        ctx.fillStyle = fg;
        for (let x = 8; x < w - 8; x += 8) {
          const a = (0.15 + r() * 0.75) * h * 0.4;
          ctx.fillRect(x, h / 2 - a, 4, a * 2);
        }
      } else if (content === 'chart') {
        ctx.fillStyle = fg;
        for (let i = 0; i < 7; i++) {
          const bh = h * (0.2 + 0.1 * i + r() * 0.15);
          ctx.fillRect(w * (0.1 + i * 0.12), h * 0.9 - bh, w * 0.08, bh);
        }
      } else if (content === 'code' || content === 'text') {
        for (let y = 14; y < h - 10; y += 16) {
          ctx.fillStyle = content === 'code' && r() < 0.4 ? '#ff6fb5' : fg;
          ctx.fillRect(12 + (content === 'code' ? Math.floor(r() * 3) * 16 : 0), y, w * (0.2 + r() * 0.55), 7);
        }
      } else if (content && content !== 'blank') {
        drawFitted(ctx, content, w * 0.08, h * 0.15, w * 0.84, h * 0.7, { color: fg });
      }
    }, { lit: 1 });
  }

  function monitor({ width = 0.6, height = 0.36, content = 'waveform', seed = 1 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.2, 0.02, 0.15, dark, 'metal', [0, 0, 0]));
    group.add(block(0.04, 0.12, 0.04, dark, 'metal', [0, 0, -0.03]));
    group.add(block(width + 0.04, height + 0.04, 0.04, dark, 'metal', [0, 0.1, -0.03]));
    const screen = screenPicture(content, width, height, seed);
    screen.position.set(0, 0.12 + height / 2, -0.005);
    group.add(screen);
    group.userData = { kind: 'monitor' };
    return group;
  }

  function laptop({ content = 'code', seed = 2 } = {}) {
    const group = new THREE.Group();
    group.add(block(0.36, 0.02, 0.25, dark, 'metal', [0, 0, 0]));
    const lid = new THREE.Group();
    lid.position.set(0, 0.02, -0.12);
    lid.rotation.x = -0.25;
    lid.add(block(0.36, 0.24, 0.015, dark, 'metal', [0, 0, 0]));
    const screen = screenPicture(content, 0.32, 0.2, seed);
    screen.position.set(0, 0.12, 0.01);
    lid.add(screen);
    group.add(lid);
    group.userData = { kind: 'laptop' };
    return group;
  }

  // a microphone on a boom arm clamped to a desk edge, reaching `reach` toward +z, its head
  // `rise` above the desk: put it at a desk's edge facing whoever speaks into it
  function microphone({ reach = 0.42, rise = 0.32, color = dark, foam = accent } = {}) {
    const group = new THREE.Group();
    group.add(block(0.06, 0.08, 0.06, color, 'metal', [0, 0, 0]));
    group.add(block(0.03, rise + 0.08, 0.03, color, 'metal', [0, 0.08, 0]));
    const arm = block(0.025, 0.025, reach, color, 'metal', [0, rise + 0.12, reach / 2]);
    group.add(arm);
    const head = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.04, 0.16, 12), style.material(color, 'metal'));
    head.position.set(0, rise + 0.06, reach);
    group.add(style.finish(head, color, 'metal'));
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.055, 12, 10), style.material(foam, 'cloth'));
    ball.position.set(0, rise + 0.15, reach);
    group.add(style.finish(ball, foam, 'cloth'));
    group.userData = { kind: 'microphone', head: V(0, rise + 0.12, reach) };
    return group;
  }

  function mug({ color = P.goods[0] } = {}) {
    const mesh = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.04, 0.1, 12), style.material(color, 'goods'));
    mesh.position.y = 0.05;
    const group = new THREE.Group();
    group.add(style.finish(mesh, color, 'goods'));
    group.userData = { kind: 'mug' };
    return group;
  }

  // soft square panels in a grid on a wall: the look of a recording room
  function acousticPanels({ columns = 4, rows = 2, size = 0.55, colors = [accent, P.trim] } = {}) {
    const group = new THREE.Group();
    for (let c = 0; c < columns; c++) {
      for (let r = 0; r < rows; r++) {
        group.add(block(size, size, 0.06, colors[(c + r) % colors.length], 'cloth', [(c - (columns - 1) / 2) * (size + 0.08), r * (size + 0.08), 0.03]));
      }
    }
    group.userData = { kind: 'panels', width: columns * (size + 0.08) };
    return group;
  }

  // the brand on a wall: a lit sign with the exact words, on a backing board
  function wallSign(text, { width = 2.6, height = 0.6, background = P.sign, color = P.signText } = {}) {
    const group = new THREE.Group();
    group.add(block(width + 0.16, height + 0.16, 0.06, P.trim, 'trim', [0, -0.08, 0]));
    const face = signText(text, { width, height, background, color });
    face.position.set(0, height / 2, 0.065);
    group.add(face);
    group.userData = { kind: 'wallSign', text, center: V(0, height / 2, 0.07) };
    return group;
  }

  // a framed picture: abstract shapes (no words unless given)
  function poster({ width = 0.8, height = 1.0, text = null, seed = 5 } = {}) {
    const group = new THREE.Group();
    group.add(block(width + 0.08, height + 0.08, 0.04, P.trim, 'trim', [0, -0.04, 0]));
    const r = rng(seed);
    const art = text ? signText(text, { width, height, background: accent, color: P.signText }) : picture(width, height, (ctx, w, h) => {
      ctx.fillStyle = css(P.goods[Math.floor(r() * P.goods.length)]);
      ctx.fillRect(0, 0, w, h);
      for (let i = 0; i < 4; i++) {
        ctx.fillStyle = css(P.goods[Math.floor(r() * P.goods.length)]);
        ctx.beginPath();
        ctx.arc(r() * w, r() * h, (0.15 + r() * 0.3) * w, 0, 7);
        ctx.fill();
      }
    }, { lit: 0.3 });
    art.position.set(0, height / 2, 0.045);
    group.add(art);
    group.userData = { kind: 'poster' };
    return group;
  }

  // a light box that glows while something is live (a recording, a show)
  function onAirLight({ width = 0.7, height = 0.28, color = 0xff2a3a, text = null } = {}) {
    const group = new THREE.Group();
    group.add(block(width + 0.06, height + 0.06, 0.08, dark, 'metal', [0, -0.03, 0]));
    const face = text
      ? signText(text, { width, height, background: color, color: '#ffffff' })
      : picture(width, height, (ctx, w, h) => {
        ctx.fillStyle = css(color);
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = '#ffffff';
        ctx.beginPath(); ctx.arc(w / 2, h * 0.42, h * 0.2, 0, 7); ctx.fill();
        ctx.fillRect(w / 2 - h * 0.04, h * 0.55, h * 0.08, h * 0.25);
        ctx.fillRect(w / 2 - h * 0.15, h * 0.78, h * 0.3, h * 0.06);
      }, { lit: 1 });
    face.position.set(0, height / 2, 0.085);
    group.add(face);
    group.userData = { kind: 'onAir' };
    return group;
  }

  function clock({ size = 0.4 } = {}) {
    const face = picture(size, size, (ctx, w, h) => {
      ctx.fillStyle = '#ffffff';
      ctx.beginPath(); ctx.arc(w / 2, h / 2, w / 2 - 4, 0, 7); ctx.fill();
      ctx.strokeStyle = '#14121c'; ctx.lineWidth = w * 0.05;
      ctx.stroke();
      ctx.beginPath(); ctx.moveTo(w / 2, h / 2); ctx.lineTo(w / 2, h * 0.2); ctx.moveTo(w / 2, h / 2); ctx.lineTo(w * 0.72, h / 2); ctx.stroke();
    }, { lit: 0.2 });
    face.userData = { kind: 'clock' };
    return face;
  }

  // a door in a wall (mount it): frame, panel and handle
  function door({ color = wood, frame = P.trim } = {}) {
    const group = new THREE.Group();
    group.add(block(1.1, 2.2, 0.05, frame, 'trim', [0, 0, 0.0]));
    group.add(block(0.92, 2.1, 0.06, color, 'wood', [0, 0, 0.03]));
    group.add(block(0.06, 0.06, 0.08, dark, 'metal', [0.36, 1.0, 0.07]));
    group.userData = { kind: 'door' };
    return group;
  }

  function box({ width = 0.5, height = 0.4, depth = 0.4, color = 0xc8a26b } = {}) {
    const mesh = block(width, height, depth, color, 'wood', [0, 0, 0]);
    mesh.userData = { kind: 'box' };
    return mesh;
  }

  // a stack of paper; userData.count shows that many sheets
  function paperStack({ count = 12 } = {}) {
    const group = new THREE.Group();
    const sheet = new THREE.MeshBasicMaterial({ color: 0xffffff });
    for (let i = 0; i < count; i++) {
      const page = new THREE.Mesh(new THREE.BoxGeometry(0.21, 0.004, 0.3), sheet);
      page.position.y = 0.002 + i * 0.005;
      page.rotation.y = (i % 3 - 1) * 0.03;
      group.add(page);
    }
    group.userData = { kind: 'paper' };
    return group;
  }

  // An office copier on the floor. print(t, start, end, sheets) slides sheets out of its slot into
  // the tray one after another while its light blinks; userData.stack is the pile in the tray (the
  // plan hands it to whoever takes it), at('tray') is where to reach for it.
  function printer({ color = P.trim, panel = accent } = {}) {
    const group = new THREE.Group();
    const w = 0.95;
    const d = 0.7;
    group.add(block(w, 0.95, d, color, 'trim', [0, 0, 0]));
    group.add(block(w - 0.06, 0.04, d - 0.1, dark, 'metal', [0, 0.95, 0]));
    group.add(block(w, 0.08, d, color, 'trim', [0, 0.99, 0]));
    for (const y of [0.15, 0.4]) group.add(block(w - 0.1, 0.02, 0.02, dark, 'metal', [0, y, d / 2]));
    const slot = block(0.5, 0.03, 0.06, dark, 'metal', [0, 0.78, d / 2 - 0.02]);
    group.add(slot);
    const tray = block(0.4, 0.02, 0.38, dark, 'metal', [0, 0.66, d / 2 + 0.18]);
    tray.rotation.x = -0.08;
    group.add(tray);
    const screen = screenPicture('chart', 0.22, 0.12, 3);
    screen.rotation.x = -0.9;
    screen.position.set(w / 2 - 0.2, 1.1, d / 2 - 0.08);
    group.add(screen);
    const light = new THREE.Mesh(new THREE.SphereGeometry(0.025, 8, 6), glowMaterial(0x2bff88));
    light.position.set(-w / 2 + 0.12, 1.08, d / 2 - 0.05);
    group.add(light);
    const stack = new THREE.Group();
    stack.position.set(0, 0.69, d / 2 + 0.2);
    group.add(stack);
    const sheets = [];
    const paper = new THREE.MeshBasicMaterial({ color: 0xffffff });
    for (let i = 0; i < 12; i++) {
      const page = new THREE.Mesh(new THREE.BoxGeometry(0.21, 0.004, 0.3), paper);
      page.visible = false;
      stack.add(page);
      sheets.push(page);
    }
    noShadow(group);
    group.userData = {
      kind: 'printer',
      stack,
      tray: V(0, 0.75, d / 2 + 0.2),
      front: V(0, 0, d / 2 + 0.75),
      print(t, start, end, count = 6) {
        const n = Math.min(sheets.length, count);
        const every = (end - start) / Math.max(1, n);
        const busy = t >= start && t <= end + 0.3;
        light.material.color.set(busy && Math.floor(t * 6) % 2 ? 0xffe600 : 0x2bff88);
        sheets.forEach((page, i) => {
          const begin = start + i * every;
          const k = clamp01((t - begin) / Math.min(0.7, every));
          page.visible = i < n && t >= begin;
          // out of the slot (behind the tray) forward and down onto the pile
          page.position.set(0, lerp(0.09, i * 0.005, k), lerp(-0.22, 0, k));
          page.rotation.x = lerp(-0.2, 0, k);
        });
      },
      at(name) { group.updateMatrixWorld(true); return group.localToWorld(group.userData[name].clone()); },
    };
    return group;
  }

  function coffeeMachine({ color = dark } = {}) {
    const group = new THREE.Group();
    group.add(block(0.45, 0.5, 0.4, color, 'metal', [0, 0, 0]));
    group.add(block(0.45, 0.06, 0.45, P.trim, 'trim', [0, 0.5, 0]));
    group.add(block(0.08, 0.1, 0.08, P.trim, 'metal', [0, 0.3, 0.22]));
    const light = new THREE.Mesh(new THREE.SphereGeometry(0.02, 8, 6), glowMaterial(0xff2a3a));
    light.position.set(0.15, 0.42, 0.205);
    group.add(light);
    group.userData = { kind: 'coffeeMachine' };
    return group;
  }

  const PROPS = {
    table, desk, chair, stool, sofa, counter, shelf, plant, floorLamp, pendantLight, rug, monitor, laptop,
    microphone, mug, acousticPanels, wallSign, poster, onAirLight, clock, box, paperStack, printer, coffeeMachine, door,
    window: windowPane,
  };

  // ---- whole sets -------------------------------------------------------------------------
  // Each returns { group, bounds, spots, props, room }: spots are named places -- { position,
  // yaw, seat?: chair } -- for people to sit, stand and walk to; props are the named things.

  function spot(position, yaw = 0, extra = {}) { return { position: position.clone ? position.clone() : V(...position), yaw, ...extra }; }

  // Two (or more) people across a desk with microphones on arms, headphones, screens, sound panels
  // and the brand's sign on the wall behind them, an ON-AIR style light, a shelf, plants.
  function podcastStudio({ brand = null, sign = null, people = 2, width = 8, depth = 7 } = {}) {
    const space = room({ width, depth, window: 'right' });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    const spots = {};
    const deskTop = 0.75;
    props.desk = at(table({ width: 2.4, depth: 1.1 }), 0, 0, -0.6);
    group.add(props.desk);
    // seats at the desk's ends, turned toward each other and a little toward the camera
    const seats = people === 1 ? [[0, -1.3, 0.0]] : people === 3 ? [[-1.55, -0.6, 1.25], [0, -1.45, 0], [1.55, -0.6, -1.25]] : [[-1.55, -0.55, 1.2], [1.55, -0.55, -1.2]];
    seats.forEach(([x, z, yaw], i) => {
      const c = at(chair({}), x, 0, z, yaw);
      group.add(c);
      props[`chair${i + 1}`] = c;
      const name = ['host', 'guest', 'guest2'][i];
      spots[name] = spot(c.localToWorld(c.userData.seat.clone()), yaw, { seat: c });
      // a microphone on the desk edge in front of them, reaching toward their mouth
      const toward = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
      const base = V(x, deskTop, z).addScaledVector(toward, 0.75);
      const m = at(microphone({ reach: 0.38, rise: 0.36 }), base.x, deskTop, base.z, yaw + Math.PI);
      group.add(m);
      props[`mic${i + 1}`] = m;
      const screen = at(monitor({ content: 'waveform', seed: i + 2 }), base.x * 0.55, deskTop, -1.0, 0);
      group.add(screen);
      group.add(at(mug({ color: P.goods[i + 1] }), base.x * 0.4 + 0.15, deskTop, -0.25));
    });
    props.panels = space.userData.mount(acousticPanels({ columns: 6, rows: 2 }), 'back', width / 2, 1.0);
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width / 2, 2.25);
    props.onAir = space.userData.mount(onAirLight({}), 'back', width - 1.0, 2.35);
    props.shelf = space.userData.mount(shelf({}), 'left', 1.6, 0, 0.2);
    props.plant = at(plant({}), width / 2 - 0.6, 0, -depth / 2 + 0.6);
    group.add(props.plant);
    group.add(at(plant({ height: 0.8 }), -width / 2 + 0.6, 0, -depth / 2 + 0.6));
    props.lamp = at(floorLamp({}), -width / 2 + 0.7, 0, 0.6);
    group.add(props.lamp);
    group.add(at(rug({ width: 4.6, depth: 3 }), 0, 0, -0.6));
    spots.center = spot([0, 0, 0.8], Math.PI);
    spots.door = spot([width / 2 - 0.6, 0, 0.6], -Math.PI / 2);
    props.door = space.userData.mount(door({}), 'right', depth / 2 + 0.6, 0);
    spots.sign = spot([0, 2.5, -depth / 2 + 0.1], 0);
    noShadow(group);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, -0.6) };
  }

  // An office: desks with screens, a copier against the wall with room to stand at it, plants,
  // shelves, a window, and the brand on the wall.
  function office({ brand = null, sign = null, width = 10, depth = 8 } = {}) {
    const space = room({ width, depth, window: 'left' });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    const spots = {};
    [[-2.6, -1.2], [-2.6, 1.0], [0.4, -1.2]].forEach(([x, z], i) => {
      const d = at(desk({}), x, 0, z, 0);
      group.add(d);
      group.add(at(monitor({ content: ['chart', 'code', 'text'][i], seed: i + 4 }), x - 0.2, 0.75, z - 0.15));
      group.add(at(laptop({ seed: i + 7 }), x + 0.45, 0.75, z + 0.1));
      const c = at(chair({}), x, 0, z + 0.75, Math.PI);
      group.add(c);
      spots[`desk${i + 1}`] = spot(c.localToWorld(c.userData.seat.clone()), Math.PI, { seat: c });
    });
    props.printer = at(printer({}), width / 2 - 1.3, 0, -depth / 2 + 0.6, 0);
    group.add(props.printer);
    group.add(at(paperStack({ count: 20 }), width / 2 - 2.2, 0, -depth / 2 + 0.4));
    group.add(at(box({}), width / 2 - 2.3, 0, -depth / 2 + 0.45));
    spots.printer = spot(props.printer.userData.at('front'), Math.PI);
    spots.door = spot([width / 2 - 0.6, 0, 0.8], -Math.PI / 2);
    props.door = space.userData.mount(door({}), 'right', depth / 2 + 0.8, 0);
    spots.window = spot([-width / 2 + 1.2, 0, 0.5], -Math.PI / 2);
    spots.center = spot([1.5, 0, 1.6], Math.PI);
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width * 0.38, 2.15);
    props.shelf = space.userData.mount(shelf({ seed: 9 }), 'back', 1.2, 0, 0.2);
    group.add(at(plant({}), width / 2 - 0.5, 0, depth / 2 - 1.5));
    group.add(at(plant({ height: 1.4 }), -width / 2 + 0.5, 0, -depth / 2 + 0.5));
    space.userData.mount(poster({ seed: 12 }), 'right', depth * 0.6, 1.3);
    space.userData.mount(clock({}), 'back', width * 0.75, 2.4);
    noShadow(group);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, -1) };
  }

  // A café: a counter with a coffee machine, stools, small tables, hanging lights, a menu of
  // pictures (no words) and the brand on the wall.
  function cafe({ brand = null, sign = null, width = 10, depth = 8 } = {}) {
    const space = room({ width, depth, window: 'left', lights: false });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    const spots = {};
    props.counter = at(counter({ width: 3.6 }), 1.5, 0, -depth / 2 + 1.3);
    group.add(props.counter);
    props.coffee = at(coffeeMachine({}), 2.6, 1.05, -depth / 2 + 1.2);
    group.add(props.coffee);
    [0.6, 1.4].forEach((x, i) => group.add(at(mug({ color: P.goods[i] }), x, 1.05, -depth / 2 + 1.35)));
    spots.barista = spot([1.5, 0, -depth / 2 + 0.55], 0);
    spots.order = spot([1.0, 0, -depth / 2 + 2.25], Math.PI);
    [[-2.8, -0.6], [-2.8, 1.8], [0.2, 1.4]].forEach(([x, z], i) => {
      group.add(at(table({ width: 0.9, round: true }), x, 0, z));
      for (const side of [-1, 1]) {
        const c = at(chair({ office: false }), x + side * 0.75, 0, z, -side * Math.PI / 2);
        group.add(c);
        spots[`table${i + 1}${side < 0 ? 'a' : 'b'}`] = spot(c.localToWorld(c.userData.seat.clone()), -side * Math.PI / 2, { seat: c });
      }
      group.add(at(mug({ color: P.goods[(i + 2) % P.goods.length] }), x + 0.15, 0.75, z));
    });
    for (const x of [-2.8, 0.2, 1.5]) group.add(at(pendantLight({}), x, 3.2, x === 1.5 ? -depth / 2 + 1.3 : 0.4));
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width * 0.65, 2.35);
    props.shelf = space.userData.mount(shelf({ seed: 3, height: 1.2 }), 'back', width * 0.65, 0.95, 0.2);
    space.userData.mount(poster({ seed: 2 }), 'right', depth * 0.5, 1.3);
    group.add(at(plant({ height: 1.3 }), -width / 2 + 0.6, 0, depth / 2 - 1.2));
    spots.door = spot([width / 2 - 0.6, 0, 0.6], -Math.PI / 2);
    props.door = space.userData.mount(door({}), 'right', depth / 2 + 0.6, 0);
    spots.center = spot([-0.8, 0, 0.6], Math.PI);
    noShadow(group);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, -1) };
  }

  // A shop: shelves of goods along the back wall, a counter with a screen, a display table with
  // boxes, a window and the brand over the counter. The clerk stands behind the counter, the
  // customer in front of it.
  function shop({ brand = null, sign = null, width = 10, depth = 8 } = {}) {
    const space = room({ width, depth, window: 'left' });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    const spots = {};
    props.counter = at(counter({ width: 3 }), 2.5, 0, -1.8);
    group.add(props.counter);
    props.register = at(monitor({ content: 'text', seed: 3 }), 3.2, 1.05, -1.95);
    group.add(props.register);
    [1.3, 3.1, 4.9].forEach((x, i) => {
      const unit = space.userData.mount(shelf({ seed: 3 + i }), 'back', x, 0, 0.2);
      if (i === 0) props.shelf = unit;
    });
    props.display = at(table({ width: 1.5, depth: 0.8 }), -2.6, 0, 0.6);
    group.add(props.display);
    [-0.45, 0, 0.45].forEach((x, i) => group.add(at(box({ width: 0.3, height: 0.25, depth: 0.3, color: P.goods[i % P.goods.length] }), -2.6 + x, 0.75, 0.6)));
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width * 0.78, 2.35);
    space.userData.mount(poster({ seed: 6 }), 'right', depth * 0.3, 1.3);
    group.add(at(plant({ height: 1.3 }), -width / 2 + 0.6, 0, depth / 2 - 1.2));
    spots.clerk = spot([2.5, 0, -2.5], 0);
    spots.customer = spot([2.3, 0, -0.85], Math.PI);
    spots.browse = spot([-1.3, 0, 0.6], -Math.PI / 2);
    spots.door = spot([width / 2 - 0.6, 0, 0.6], -Math.PI / 2);
    props.door = space.userData.mount(door({}), 'right', depth / 2 + 0.6, 0);
    spots.center = spot([-0.6, 0, 1.4], Math.PI);
    noShadow(group);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, -1) };
  }

  // A reception: a long desk with a screen and forms, a waiting area with a sofa and a low table,
  // plants, a window and the brand on the wall. The receptionist sits behind the desk; visitors
  // stand in front of it or wait on the sofa.
  function reception({ brand = null, sign = null, width = 10, depth = 8 } = {}) {
    const space = room({ width, depth, window: 'right' });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    const spots = {};
    props.desk = at(counter({ width: 3.6 }), 0, 0, -1.9);
    group.add(props.desk);
    group.add(at(monitor({ content: 'text', seed: 5 }), -0.9, 1.05, -2.0));
    group.add(at(mug({ color: P.goods[1] }), -1.5, 1.05, -1.8));
    props.forms = at(paperStack({ count: 6 }), 0.9, 1.05, -1.85);
    group.add(props.forms);
    group.add(at(rug({ width: 2.6, depth: 2.2 }), -3.4, 0, 1.2));
    props.sofa = at(sofa({ width: 2.2 }), -4.0, 0, 1.2, Math.PI / 2);
    group.add(props.sofa);
    props.table = at(table({ width: 0.9, depth: 0.6, height: 0.45 }), -2.9, 0, 1.2, Math.PI / 2);
    group.add(props.table);
    group.add(at(mug({ color: P.goods[2] }), -2.9, 0.45, 1.2));
    spots.wait1 = spot(props.sofa.localToWorld(props.sofa.userData.seats[0].clone()), Math.PI / 2, { seat: props.sofa });
    spots.wait2 = spot(props.sofa.localToWorld(props.sofa.userData.seats[1].clone()), Math.PI / 2, { seat: props.sofa });
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width / 2, 2.4);
    props.shelf = space.userData.mount(shelf({ seed: 8 }), 'back', width * 0.85, 0, 0.2);
    space.userData.mount(clock({}), 'back', width * 0.25, 2.4);
    group.add(at(plant({ height: 1.4 }), width / 2 - 0.5, 0, depth / 2 - 1.5));
    group.add(at(plant({}), -width / 2 + 0.5, 0, -depth / 2 + 0.5));
    spots.reception = spot([0, 0, -2.6], 0);
    spots.visitor = spot([0.3, 0, -0.85], Math.PI);
    spots.door = spot([width / 2 - 0.6, 0, 0.6], -Math.PI / 2);
    props.door = space.userData.mount(door({}), 'right', depth / 2 + 0.6, 0);
    spots.center = spot([1.5, 0, 1.4], Math.PI);
    noShadow(group);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, -1) };
  }

  // An empty room to furnish yourself with the props. Anything placed in it can be walked to or
  // sat on by its id.
  function emptyRoom({ brand = null, sign = null, width = 9, depth = 8 } = {}) {
    const space = room({ width, depth });
    const group = new THREE.Group();
    group.add(space);
    const props = {};
    if (brand) props.sign = space.userData.mount(wallSign(brand, { width: Math.min(3.4, 0.4 + brand.length * 0.17), ...sign }), 'back', width / 2, 2.2);
    const spots = {
      center: spot([0, 0, 0], Math.PI),
      back: spot([0, 0, -depth / 2 + 1.2], 0),
      front: spot([0, 0, depth / 2 - 1.2], Math.PI),
      left: spot([-width / 2 + 1.2, 0, 0], Math.PI / 2),
      right: spot([width / 2 - 1.2, 0, 0], -Math.PI / 2),
      door: spot([width / 2 - 0.6, 0, depth / 2 - 1.4], -Math.PI / 2),
    };
    props.door = space.userData.mount(door({}), 'right', depth - 1.4, 0);
    return { group, room: space, bounds: space.userData.bounds, spots, props, focus: V(0, 1.1, 0) };
  }

  const SETS = { podcastStudio, office, cafe, shop, reception, room: emptyRoom };

  return { room, ...PROPS, PROPS, SETS, podcastStudio, office, cafe, shop, reception, emptyRoom };
}
