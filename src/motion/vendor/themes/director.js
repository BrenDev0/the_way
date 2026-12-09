// The camera, directed: a shot names what it is (a wide shot, a close-up, a reaction, over the
// shoulder, an insert on a thing, a follow...) and who or what it is of, and the director works
// out where the camera goes to frame them in this picture's shape -- vertical or horizontal --
// and how it moves during the shot. It never stands still (a slow move and a little hand-held
// drift), it stays inside the set, and every shot is its own framing, so cutting between them
// reads as an edited film rather than a security camera.

import * as THREE from 'three';
import { clamp01, easeInOutCubic, lerp } from './common.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
const deg = THREE.MathUtils.degToRad;

export const SHOT_TYPES = ['wide', 'medium', 'closeUp', 'reaction', 'overShoulder', 'twoShot', 'insert', 'follow', 'orbit', 'high', 'sign'];
export const MOVES = ['pushIn', 'pullOut', 'truckLeft', 'truckRight', 'orbitLeft', 'orbitRight', 'rise', 'fall', 'static'];

// What each kind of shot puts in the frame: how tall a slice of the world (metres), the lens,
// how far round from the subject's face the camera stands, and how high relative to the eyes.
// `across` is the least width it shows: a vertical picture is narrow, and a close-up sized by
// height alone would be all face.
const FRAMING = {
  wide: { height: 3.0, across: 3.6, fov: 58, angle: 0.0, lift: 0.4 },
  twoShot: { height: 1.7, across: 2.2, fov: 48, angle: 0.0, lift: 0.2 },
  medium: { height: 1.2, across: 1.3, fov: 42, angle: 0.55, lift: 0.08 },
  closeUp: { height: 0.7, across: 0.95, fov: 36, angle: 0.65, lift: 0.06 },
  reaction: { height: 0.7, across: 0.95, fov: 36, angle: 0.65, lift: 0.06 },
  insert: { height: 0.7, across: 0.9, fov: 38, angle: 0.3, lift: 0.5 },
  orbit: { height: 1.6, across: 1.8, fov: 46, angle: 0.0, lift: 0.3 },
  high: { height: 3.6, across: 4.0, fov: 55, angle: 0.0, lift: 2.4 },
  sign: { height: 1.4, across: 1.6, fov: 42, angle: 0.15, lift: -0.25 },
};

// the world point that stands for a subject at this moment, and the way it faces
export function anchorOf(subject, kind = 'medium') {
  const u = subject.userData ?? {};
  if (u.kind === 'person') {
    const eyes = u.eyes();
    const chest = u.chest();
    const point = kind === 'closeUp' || kind === 'reaction' ? eyes.clone().add(V(0, -0.05, 0))
      : kind === 'medium' ? eyes.clone().lerp(chest, 0.55)
        : chest;
    return { point, yaw: subject.rotation.y + (u.headYaw ?? 0), person: true, eyes };
  }
  subject.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(subject);
  const facing = V(0, 0, 1).applyQuaternion(subject.getWorldQuaternion(new THREE.Quaternion()));
  const size = box.getSize(V());
  const across = Math.abs(facing.x) > Math.abs(facing.z) ? size.z : size.x;
  const deep = Math.abs(facing.x) > Math.abs(facing.z) ? size.x : size.z;
  const flat = { x: across, y: size.y, z: deep };
  let point;
  if (kind === 'sign' && typeof u.at === 'function') {
    try { point = u.at('signCenter'); } catch { point = null; }
  }
  const focus = u.center ?? u.tray;
  if (!point) point = focus ? subject.localToWorld(focus.clone()) : box.getCenter(V()).addScaledVector(facing, deep / 2);
  if (kind === 'sign' && typeof u.at === 'function') return { point, yaw: Math.atan2(facing.x, facing.z), person: false, size: V(Math.min(across, 5), 1.2, 0.3) };
  return { point, yaw: Math.atan2(facing.x, facing.z), person: false, size: V(flat.x, flat.y, flat.z) };
}

export function createDirector(stage, { bounds = null, front = 0 } = {}) {
  const { camera } = stage;
  const aspect = camera.aspect;
  const portrait = aspect < 1;

  // the lens for a shot: vertical pictures get a taller view so the same subject still fits across
  const lens = (fov) => (portrait ? Math.min(78, fov * 1.4) : fov);

  // how far back to stand to fit `tall` metres of height and `across` metres of width
  function distanceFor(tall, across, fov) {
    const v = deg(fov) / 2;
    const h = Math.atan(Math.tan(v) * aspect);
    return Math.max(tall / 2 / Math.tan(v), across / 2 / Math.tan(h));
  }

  function keepInside(position) {
    if (!bounds) return position;
    position.x = THREE.MathUtils.clamp(position.x, bounds.minX, bounds.maxX);
    position.z = THREE.MathUtils.clamp(position.z, bounds.minZ, bounds.maxZ);
    position.y = THREE.MathUtils.clamp(position.y, bounds.minY ?? -Infinity, bounds.maxY ?? Infinity);
    return position;
  }

  // Something between the camera and the subject (a screen, a shelf, another person) spoils the
  // shot: look round for the nearest angle -- to either side, then higher -- with a clear view.
  const ray = new THREE.Raycaster();
  function blockersFor(subjects) {
    stage.scene.updateMatrixWorld(true);
    const mine = new Set();
    for (const s of subjects) s.traverse?.((o) => mine.add(o));
    const blockers = [];
    stage.scene.traverse((o) => { if (o.isMesh && o.visible && !mine.has(o) && !o.material?.transparent) blockers.push(o); });
    return blockers;
  }

  // Does `from` see `centre` clearly? A fan of sight lines over the subject, not one: a screen
  // beside the line still fills the frame. `size` is about how much of the world the shot shows.
  function sees(from, centre, blockers, size = 1.2) {
    const flat = centre.clone().sub(from).setY(0).normalize();
    const side = V(flat.z, 0, -flat.x);
    const k = Math.min(1, size / 1.2);
    return ![[0, 0], [0.35, 0], [-0.35, 0], [0, 0.3], [0, -0.25], [0.3, 0.25], [-0.3, 0.25]].some(([a, b]) => {
      const point = centre.clone().addScaledVector(side, a * k).add(V(0, b * k, 0));
      const toward = point.clone().sub(from);
      const length = toward.length();
      const solid = (h) => {
        const geometry = h.object.geometry;
        if (geometry && !geometry.boundingSphere) geometry.computeBoundingSphere();
        return (geometry?.boundingSphere?.radius ?? 1) > 0.06;
      };
      // both ways: a wall is only seen from its outside, and the camera may be inside one
      ray.near = 0.05;
      ray.far = length - 0.3;
      ray.set(from, toward.clone().normalize());
      if (ray.intersectObjects(blockers, false).some(solid)) return true;
      ray.near = 0.3;
      ray.far = length - 0.05;
      ray.set(point, toward.normalize().negate());
      return ray.intersectObjects(blockers, false).some(solid);
    });
  }

  const inside = (p) => !bounds || (p.x > bounds.minX - 0.05 && p.x < bounds.maxX + 0.05 && p.z > bounds.minZ - 0.05 && p.z < bounds.maxZ + 0.05);

  // Something between the camera and the subject (a screen, a counter, another person) spoils the
  // shot: try the nearest angles first -- a little round, a little higher -- then further round.
  function clearAngle(centre, yaw, distance, lift, subjects, size, keepAway = null) {
    const blockers = blockersFor(subjects);
    const tries = [];
    for (const extra of [0, 0.35, 0.8]) for (const turn of [0, 0.35, -0.35, 0.7, -0.7, 1.05, -1.05, 1.45, -1.45]) tries.push({ yaw: turn, lift: extra, cost: Math.abs(turn) + extra * 0.9 });
    tries.sort((a, b) => a.cost - b.cost);
    for (const option of tries) {
      const dir = V(Math.sin(yaw + option.yaw), 0, Math.cos(yaw + option.yaw));
      const from = centre.clone().addScaledVector(dir, distance).add(V(0, lift + option.lift, 0));
      const crowded = keepAway && keepAway.points.some((p) => Math.hypot(p.x - from.x, p.z - from.z) < keepAway.gap);
      if (inside(from) && !crowded && sees(from, centre, blockers, size)) return option;
    }
    return { yaw: 0, lift: 0.9 };
  }

  // a little hand-held life: never a frozen frame
  const drift = (t, seed) => V(Math.sin(t * 0.9 + seed) * 0.018, Math.sin(t * 1.3 + seed * 2) * 0.012, Math.sin(t * 0.7 + seed * 3) * 0.015);

  // Where the camera is, and what it looks at, for `shot` at second t.
  //   shot: { from, to, type, subjects: [objects], over: object|null, move, side: -1|1, seed }
  function frame(shot, t) {
    const span = Math.max(0.001, shot.to - shot.from);
    const u = easeInOutCubic(clamp01((t - shot.from) / span));
    const kind = FRAMING[shot.type] ? shot.type : 'medium';
    const f = FRAMING[kind];
    const fov = lens(shot.fov ?? f.fov);
    const side = shot.side ?? 1;
    const anchors = shot.subjects.map((s) => anchorOf(s, kind));
    const centre = anchors.reduce((sum, a) => sum.add(a.point), V()).multiplyScalar(1 / Math.max(1, anchors.length));
    let position;
    let target = centre.clone();

    if (shot.type === 'follow' && anchors[0]) {
      // behind and beside them, looking where they go
      // an operator who picks a spot in the open, pans with them and walks half as far as they do
      const s = shot.subjects[0];
      const yaw = s.rotation.y;
      const fwd = V(Math.sin(yaw), 0, Math.cos(yaw));
      if (!shot.base) {
        let best = null;
        const blockers = blockersFor([s]);
        const chest = s.position.clone().add(V(0, 1.2, 0));
        for (const reach of [3.2, 2.4]) {
          for (const turn of [0.9, 1.3, 0.5, 1.7, 2.2, 0.2]) {
            for (const sign of [side, -side]) {
              const a = yaw + Math.PI - turn * sign;
              const p = s.position.clone().add(V(Math.sin(a) * reach, 1.6, Math.cos(a) * reach));
              if (inside(p) && sees(p, chest, blockers, 1.6)) { best = p; break; }
            }
            if (best) break;
          }
          if (best) break;
        }
        shot.base = { camera: best ?? s.position.clone().add(V(0, 2.2, 3)), subject: s.position.clone() };
      }
      position = shot.base.camera.clone().addScaledVector(s.position.clone().sub(shot.base.subject), 0.5);
      target = s.position.clone().addScaledVector(fwd, 0.4).add(V(0, 1.15, 0));
    } else if (shot.type === 'overShoulder' && shot.over && anchors[0]) {
      // just behind the listener's shoulder, looking at the one who speaks
      const them = anchorOf(shot.over, 'closeUp').eyes;
      const at = anchors[0].eyes ?? anchors[0].point;
      const back = them.clone().sub(at).setY(0).normalize();
      const right = V(back.z, 0, -back.x);
      position = them.clone().addScaledVector(back, 0.7).addScaledVector(right, 0.8 * side).add(V(0, 0.2, 0));
      target = at.clone().addScaledVector(right, -0.12 * side);
    } else {
      // across the group (for wide and two-shots), or round from the subject's face
      let spread = 0;
      for (const a of anchors) spread = Math.max(spread, a.point.distanceTo(centre) * 2);
      let yaw;
      const ofPeople = anchors.some((a) => a.person);
      if ((kind === 'wide' || kind === 'twoShot' || kind === 'high' || kind === 'orbit') && (bounds || ofPeople)) yaw = front + deg(14) * side;
      else yaw = (anchors[0]?.yaw ?? front) + f.angle * side;
      if (kind === 'orbit') yaw += lerp(-0.5, 0.5, u) * side;
      const thing = anchors.length === 1 && !anchors[0].person && anchors[0].size;
      const tall = (kind === 'wide' || kind === 'high') && thing ? Math.max(f.height, anchors[0].size.y * 0.8) : kind === 'insert' && anchors[0]?.size ? Math.max(0.45, anchors[0].size.y * 0.75) : kind === 'sign' && anchors[0]?.size ? Math.max(0.9, anchors[0].size.x * 0.7) : f.height;
      const across = (kind === 'wide' || kind === 'high') && thing ? Math.max(f.across, anchors[0].size.x * 1.1) : kind === 'insert' && anchors[0]?.size ? Math.max(0.6, anchors[0].size.x * 0.9) : kind === 'sign' && anchors[0]?.size ? Math.max(anchors[0].size.x, anchors[0].size.z) * 1.25 : Math.max(f.across, spread + (kind === 'wide' || kind === 'high' ? 2.0 : kind === 'twoShot' ? 1.0 : 0.4));
      let distance = distanceFor(tall, across, fov);
      const wideKind = kind === 'wide' || kind === 'twoShot' || kind === 'high';
      if (shot.clear == null) shot.clear = clearAngle(centre, yaw, distance, f.lift, shot.subjects, tall, wideKind && anchors.length > 1 ? { points: anchors.map((a) => a.point), gap: kind === 'twoShot' ? 1.4 : 2.2 } : null);
      yaw += shot.clear.yaw;
      if (shot.move === 'pushIn') distance *= lerp(1.18, 0.9, u);
      if (shot.move === 'pullOut') distance *= lerp(0.9, 1.18, u);
      if (shot.move === 'orbitLeft' || shot.move === 'orbitRight') yaw += lerp(-0.22, 0.22, u) * (shot.move === 'orbitLeft' ? -1 : 1);
      const dir = V(Math.sin(yaw), 0, Math.cos(yaw));
      if (kind === 'wide' || kind === 'twoShot' || kind === 'high') {
        const need = distanceFor(f.height * 0.7, 0.5, fov);
        for (const a of anchors) {
          const ahead = distance - a.point.clone().sub(centre).dot(dir);
          if (ahead < need) distance += need - ahead;
        }
      }
      position = centre.clone().addScaledVector(dir, distance).add(V(0, f.lift + shot.clear.lift, 0));
      if (kind === 'high') target = centre.clone().add(V(0, -0.4, 0));
      if (shot.move === 'truckLeft' || shot.move === 'truckRight') {
        const right = V(dir.z, 0, -dir.x);
        const k = lerp(-0.45, 0.45, u) * (shot.move === 'truckLeft' ? -1 : 1);
        position.addScaledVector(right, k);
        target.addScaledVector(right, k * 0.6);
      }
      if (shot.move === 'rise') position.y += lerp(-0.35, 0.35, u);
      if (shot.move === 'fall') position.y += lerp(0.35, -0.35, u);
    }
    if (shot.type === 'follow' && shot.move === 'pushIn') position.lerp(target, lerp(0, 0.25, u));
    position.add(drift(t, shot.seed ?? 1));
    keepInside(position);
    camera.fov = fov;
    camera.updateProjectionMatrix();
    camera.position.copy(position);
    camera.lookAt(target);
    return { position, target };
  }

  return { frame, distanceFor };
}
