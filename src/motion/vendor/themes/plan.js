// A scene from a plan: the set, the people and what they do second by second, the things in the
// room, and the shots -- written as data, not code. play(plan) builds it from the theme's tested
// pieces, moves everyone, and directs the camera shot by shot; window.renderFrame is defined for
// you. A wrong name (a set, a spot, a prop, an action) stops the scene with a message that lists
// the right ones, so a plan is fixed by reading the error, not by guessing.

import * as THREE from 'three';
import { clamp01, lerp } from './common.js';
import { createDirector, MOVES, SHOT_TYPES } from './director.js';
import { walkPath } from './world.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
const smooth = (x) => THREE.MathUtils.smootherstep(clamp01(x), 0, 1);
const fail = (message) => { throw new Error(`scene plan: ${message}`); };

const ACTIONS = ['sit', 'stand', 'walk', 'talk', 'listen', 'conversation', 'nod', 'laugh', 'wave', 'point', 'look', 'type', 'reach', 'pickUp', 'carry', 'print', 'open', 'give'];

export function play(plan, { pieces, createStage, style }) {
  if (!plan || typeof plan !== 'object') fail('the plan must be an object');
  const seconds = Number(plan.seconds);
  if (!(seconds > 0)) fail('seconds is missing');
  const stage = createStage({ fov: 50 });
  const { scene } = stage;

  // ---- the set ----------------------------------------------------------------------------
  const setSpec = plan.set ?? {};
  const kind = setSpec.kind ?? 'room';
  let set;
  let floorY = 0;
  if (kind === 'street') {
    const shops = (setSpec.shops ?? []).map((shop, i) => ({ side: i % 2 ? 'right' : 'left', at: -16 - i * 14, ...shop }));
    const town = pieces.shoppingStreet({ length: setSpec.length ?? 50, shops });
    const spots = {};
    const walkX = town.street.userData.walkX;
    spots.start = { position: V(-walkX, 0, 8), yaw: Math.PI };
    spots.startRight = { position: V(walkX, 0, 8), yaw: Math.PI };
    town.shops.forEach((front, i) => {
      const n = i + 1;
      spots[`shop${n}`] = { position: front.userData.at('entrance'), yaw: front.rotation.y + Math.PI };
      spots[`shop${n}Door`] = { position: front.userData.at('threshold'), yaw: front.rotation.y + Math.PI };
      spots[`shop${n}Inside`] = { position: front.userData.at('inside'), yaw: front.rotation.y + Math.PI };
    });
    const props = {};
    town.shops.forEach((front, i) => { props[`shop${i + 1}`] = front; });
    set = { group: town.group, bounds: null, spots, props, focus: V(0, 1.4, -10) };
    floorY = 0.18;
  } else {
    const make = pieces.SETS[kind];
    if (!make) fail(`there is no set '${kind}'. Sets: ${Object.keys(pieces.SETS).join(', ')}, street`);
    set = make({ brand: setSpec.brand ?? null, sign: setSpec.sign ?? null, ...(setSpec.options ?? {}) });
  }
  scene.add(set.group);
  const things = { ...set.props };

  // paint: { material: '#hex' } recolours every part of that material (wall, floor, wood, cloth, metal, trim, leaves, goods) in a set or a thing
  const paint = (object, colors, label) => {
    for (const [name, color] of Object.entries(colors ?? {})) {
      let found = 0;
      object.traverse((part) => {
        if (part.userData?.material !== name || !part.material?.color) return;
        part.material = part.material.clone();
        part.material.color.set(color);
        if (part.material.emissive && part.material.emissiveIntensity > 0) part.material.emissive.set(color);
        found++;
      });
      if (!found) fail(`${label}: nothing is made of '${name}' to paint`);
    }
  };
  paint(set.group, setSpec.paint, 'set.paint');

  // a thing as a place: the seat of a chair, stool or sofa, or the floor in front of anything else
  const standAt = (object) => {
    object.updateMatrixWorld(true);
    const data = object.userData ?? {};
    const seat = data.seat ?? data.seats?.[0];
    if (seat) return { position: object.localToWorld(seat.clone()), yaw: object.rotation.y, seat: object };
    const size = new THREE.Box3().setFromObject(object).getSize(V());
    const yaw = object.rotation.y;
    const front = object.position.clone().add(V(Math.sin(yaw), 0, Math.cos(yaw)).multiplyScalar(size.z / 2 + 0.7));
    return { position: front.setY(0), yaw: yaw + Math.PI };
  };

  // a place: a spot's name, a thing's name, [x, z] or [x, y, z]
  const where = (place, label) => {
    if (typeof place === 'string') {
      const found = set.spots[place] ?? (things[place] && standAt(things[place]));
      if (!found) fail(`${label}: no spot or thing '${place}'. Spots: ${Object.keys(set.spots).join(', ')}; things: ${Object.keys(things).join(', ') || 'none'}`);
      return found;
    }
    if (Array.isArray(place) && (place.length === 2 || place.length === 3)) {
      const p = place.length === 2 ? V(place[0], 0, place[1]) : V(...place);
      return { position: p, yaw: null };
    }
    return fail(`${label}: a place is a spot's name or [x, z]`);
  };

  // ---- things -----------------------------------------------------------------------------
  for (const item of plan.props ?? []) {
    const make = pieces.PROPS[item.kind];
    if (!make) fail(`prop '${item.id}': no kind '${item.kind}'. Kinds: ${Object.keys(pieces.PROPS).join(', ')}`);
    const options = { ...(item.options ?? {}) };
    const object = item.kind === 'wallSign' ? make(item.text ?? fail(`prop '${item.id}': a wallSign needs its text`), options) : make({ ...(item.text ? { text: item.text, content: item.text } : {}), ...options });
    if (item.wall) {
      if (!set.room) fail(`prop '${item.id}': walls only exist indoors`);
      set.room.userData.mount(object, item.wall, item.along ?? 1, item.height ?? 1.5);
    } else {
      const place = where(item.at ?? [0, 0], `prop '${item.id}'`);
      object.position.copy(place.position);
      object.rotation.y = item.yaw != null ? THREE.MathUtils.degToRad(item.yaw) : place.yaw ?? 0;
      scene.add(object);
    }
    paint(object, item.paint, `prop '${item.id}'.paint`);
    things[item.id] = object;
  }
  // paints: [{ of: 'counter', wood: '#hex' }] recolours a thing the set already has
  for (const entry of plan.paints ?? []) {
    const { of, ...colors } = entry;
    paint(things[of] ?? fail(`paints: no thing '${of}'. Things: ${Object.keys(things).join(', ')}`), colors, `paints '${of}'`);
  }

  // ---- people -----------------------------------------------------------------------------
  const actors = {};
  for (const [i, spec] of (plan.actors ?? []).entries()) {
    if (!spec.id) fail('every actor needs an id');
    const look = spec.look ?? {};
    const who = pieces.person({ ...look, headphones: spec.headphones ?? (kind === 'podcastStudio' ? style.palette.metal : null), seed: i + 1 });
    const place = where(spec.at ?? 'center', `actor '${spec.id}'`);
    who.position.copy(place.position);
    who.position.y = floorY;
    who.rotation.y = spec.yaw != null ? THREE.MathUtils.degToRad(spec.yaw) : place.yaw ?? 0;
    scene.add(who);
    actors[spec.id] = { who, start: { ...place, position: who.position.clone(), yaw: who.rotation.y }, seat: place.seat ?? null, startsSeated: spec.seated ?? Boolean(place.seat), walks: [], sits: [], holding: [] };
  }
  const named = (id, label) => actors[id]?.who ?? things[id] ?? fail(`${label}: nothing called '${id}'. People: ${Object.keys(actors).join(', ') || 'none'}; things: ${Object.keys(things).join(', ') || 'none'}`);
  const pointOf = (target, label) => {
    if (typeof target === 'string' && (actors[target] || things[target])) {
      const object = named(target, label);
      return () => (object.userData?.kind === 'person' ? object.userData.eyes() : new THREE.Box3().setFromObject(object).getCenter(V()));
    }
    const place = where(target, label);
    return () => place.position.clone().setY(Math.max(place.position.y, 1.2));
  };

  // ---- what happens -----------------------------------------------------------------------
  const actions = (plan.actions ?? []).map((a, i) => {
    if (!ACTIONS.includes(a.do)) fail(`action ${i + 1}: no action '${a.do}'. Actions: ${ACTIONS.join(', ')}`);
    const from = Number(a.from ?? 0);
    const to = Number(a.to ?? seconds);
    if (!(to >= from)) fail(`action ${i + 1} (${a.do}) ends before it starts`);
    return { ...a, from, to, index: i };
  }).sort((a, b) => a.from - b.from);

  for (const a of actions) {
    const people = a.do === 'conversation' ? (a.between ?? fail('a conversation needs between: [ids]')) : a.who ? [a.who] : [];
    for (const id of people) if (!actors[id]) fail(`action ${a.index + 1} (${a.do}): no person '${id}'. People: ${Object.keys(actors).join(', ')}`);
    if (a.do === 'walk') {
      const actor = actors[a.who];
      const stops = [...(a.via ?? []), a.dest ?? fail(`walk ${a.index + 1}: say where to (dest: a spot or [x, z])`)];
      const last = actor.walks.at(-1);
      const begin = last ? last.end : { position: actor.start.position.clone(), yaw: actor.who.rotation.y };
      const points = [[begin.position.x, begin.position.z], ...stops.map((s) => { const p = where(s, `walk ${a.index + 1}`).position; return [p.x, p.z]; })];
      let length = 0;
      for (let k = 1; k < points.length; k++) length += Math.hypot(points[k][0] - points[k - 1][0], points[k][1] - points[k - 1][1]);
      const standUp = actorSeatedAt(actor, a.from) > 0.5 ? 0.7 : 0;
      const start = a.from + standUp;
      const speed = a.speed ?? (a.to > start ? Math.max(0.6, Math.min(2.2, length / Math.max(0.3, a.to - start))) : 1.3);
      const destination = where(stops.at(-1), `walk ${a.index + 1}`);
      actor.walks.push({ start, points, speed, end: { position: V(points.at(-1)[0], 0, points.at(-1)[1]), yaw: destination.yaw }, finish: start + length / speed, standUp, seat: destination.seat ?? null });
      if (standUp) actor.sits.push({ at: a.from, seated: false });
    }
    if ((a.do === 'print' || a.do === 'open') && !things[a.what]) fail(`action ${a.index + 1} (${a.do}): no thing '${a.what}'. Things: ${Object.keys(things).join(', ')}`);
    if (a.do === 'sit') actors[a.who].sits.push({ at: a.from, seated: true, seat: a.seat ? where(a.seat, `sit ${a.index + 1}`).seat : null });
    if (a.do === 'stand') actors[a.who].sits.push({ at: a.from, seated: false });
    if (a.do === 'pickUp') {
      const thing = things[a.what] ?? fail(`pickUp ${a.index + 1}: no thing '${a.what}'. Things: ${Object.keys(things).join(', ')}`);
      const held = thing.userData?.stack ?? thing;
      actors[a.who].holding.push({ at: a.from + 0.6, object: held, thing });
    }
    if (a.do === 'give') {
      const giver = actors[a.who];
      const receiver = actors[a.at] ?? fail(`give ${a.index + 1}: say who gets it with at: a person. People: ${Object.keys(actors).join(', ')}`);
      const moment = (a.from + a.to) / 2;
      const object = a.what
        ? (things[a.what]?.userData?.stack ?? things[a.what] ?? fail(`give ${a.index + 1}: no thing '${a.what}'. Things: ${Object.keys(things).join(', ')}`))
        : giver.holding.filter((h) => h.at <= moment).at(-1)?.object ?? fail(`give ${a.index + 1}: ${a.who} holds nothing; pickUp first or say what`);
      giver.holding.push({ at: moment, object: null });
      receiver.holding.push({ at: moment, object });
    }
  }
  for (const actor of Object.values(actors)) actor.holding.sort((x, y) => x.at - y.at);

  function actorSeatedAt(actor, t) {
    let seated = actor.startsSeated;
    for (const s of actor.sits) if (s.at <= t) seated = s.seated;
    return seated ? 1 : 0;
  }
  // 0 standing .. 1 seated, eased over the 0.7 s it takes to sit down or get up
  function seatedAmount(actor, t) {
    let value = actor.startsSeated ? 1 : 0;
    for (const s of actor.sits) {
      if (s.at > t) break;
      const target = s.seated ? 1 : 0;
      value = lerp(value, target, smooth((t - s.at) / 0.7));
    }
    return value;
  }

  const active = (a, t) => t >= a.from && t <= a.to;
  const fadeIn = (a, t, d = 0.35) => smooth((t - a.from) / d) * smooth((a.to - t) / d);

  // ---- the shots --------------------------------------------------------------------------
  const shots = (plan.shots ?? []).map((s, i) => {
    if (!SHOT_TYPES.includes(s.type)) fail(`shot ${i + 1}: no shot type '${s.type}'. Types: ${SHOT_TYPES.join(', ')}`);
    if (s.move && !MOVES.includes(s.move)) fail(`shot ${i + 1}: no move '${s.move}'. Moves: ${MOVES.join(', ')}`);
    const ids = Array.isArray(s.of) ? s.of : s.of ? [s.of] : Object.keys(actors).length ? Object.keys(actors) : [];
    const subjects = ids.map((id) => named(id, `shot ${i + 1}`));
    if (!subjects.length) subjects.push(Object.assign(new THREE.Object3D(), { position: set.focus.clone() }));
    return {
      from: Number(s.from), to: Number(s.to), type: s.type, subjects,
      over: s.over ? named(s.over, `shot ${i + 1}`) : null,
      move: s.move ?? 'pushIn', side: s.side === 'left' ? -1 : 1, seed: i * 1.7 + 1,
    };
  }).sort((a, b) => a.from - b.from);
  if (!shots.length) fail('a plan needs shots: [{ from, to, type, of, move }]');
  const director = createDirector(stage, { bounds: set.bounds, front: 0 });

  // ---- every frame ------------------------------------------------------------------------
  const homes = new Map();
  window.renderFrame = (t) => {
    const heldBy = new Map();
    for (const [id, actor] of Object.entries(actors)) {
      const now = actor.holding.filter((h) => h.at <= t).at(-1);
      actor.held = now?.object ? now : null;
      if (actor.held) heldBy.set(now.object, id);
    }
    for (const [id, actor] of Object.entries(actors)) {
      const { who } = actor;
      const u = who.userData;
      u.reset();
      // where they are: walking, or at the end of their last walk, or where they started
      const walk = actor.walks.filter((w) => w.start - w.standUp <= t).at(-1);
      let walking = false;
      if (!walk) {
        who.position.copy(actor.start.position);
        who.rotation.y = actor.start.yaw;
      } else {
        if (t < walk.start) {
          who.position.set(walk.points[0][0], floorY, walk.points[0][1]);
        } else if (t <= walk.finish) {
          walkPath(who, t, walk.points, { start: walk.start, speed: walk.speed, y: floorY });
          walking = true;
        } else {
          walkPath(who, walk.finish, walk.points, { start: walk.start, speed: walk.speed, y: floorY });
          if (walk.end.yaw != null) {
            const turn = smooth((t - walk.finish) / 0.5);
            let d = walk.end.yaw - who.rotation.y;
            d = Math.atan2(Math.sin(d), Math.cos(d));
            who.rotation.y += d * turn;
          }
          u.reset();
        }
      }
      const seated = walking ? 0 : seatedAmount(actor, t);
      const seatNow = walk && t >= walk.start ? walk.seat ?? actor.seat : actor.seat;
      if (seated > 0) u.sit(seated, seatNow?.userData?.seatHeight ?? 0.47);
      if (walking) u.pose(((t - walk.start) * walk.speed / 1.3) * Math.PI, 1);

      // what they do with their hands and face, most important last
      let gaze = null;
      let handsBusy = false;
      for (const a of actions) {
        if (!active(a, t)) continue;
        const k = fadeIn(a, t);
        const mine = a.who === id || (a.do === 'conversation' && a.between.includes(id)) || (a.do === 'give' && a.at === id);
        if (!mine) continue;
        switch (a.do) {
          case 'talk': u.talk(t, (a.energy ?? 1) * (walking ? 0.5 : 1) * k); handsBusy = true; if (a.at) gaze = pointOf(a.at, 'talk')(); break;
          case 'listen': if (seated > 0.5) u.restHands(k); u.listen(t, k); break;
          case 'conversation': {
            const turn = a.turn ?? 2.5;
            const order = a.between;
            const speaker = order[Math.floor((t - a.from) / turn) % order.length];
            const blend = smooth(((t - a.from) % turn) / 0.3);
            if (speaker === id) { u.talk(t, (a.energy ?? 1) * blend); handsBusy = true; gaze = actors[order.find((o) => o !== id)]?.who.userData.eyes(); }
            else { if (seated > 0.5) u.restHands(1); u.listen(t, 1); gaze = actors[speaker].who.userData.eyes(); }
            break;
          }
          case 'nod': u.nod(t, k); break;
          case 'laugh': u.laugh(t, k); break;
          case 'wave': u.wave(t, k); handsBusy = true; break;
          case 'point': u.point(pointOf(a.at, 'point')(), k); handsBusy = true; gaze = pointOf(a.at, 'point')(); break;
          case 'look': gaze = pointOf(a.at, 'look')(); break;
          case 'give': {
            const other = actors[a.who === id ? a.at : a.who].who.userData;
            u.reach(other.chest(), k);
            handsBusy = true;
            gaze = other.eyes();
            break;
          }
          case 'type': u.type(t, k); handsBusy = true; break;
          case 'reach': u.reach(pointOf(a.at, 'reach')(), k); handsBusy = true; gaze = pointOf(a.at, 'reach')(); break;
          case 'pickUp': {
            const thing = things[a.what];
            const spot = thing.userData?.at ? thing.userData.at('tray') : new THREE.Box3().setFromObject(thing).getCenter(V());
            const reach = smooth((t - a.from) / 0.6) * (1 - smooth((t - a.from - 0.6) / 0.5));
            if (reach > 0.01) { u.reach(spot, reach); handsBusy = true; gaze = spot; }
            break;
          }
          default: break;
        }
      }
      // anything they hold goes to their hands
      const held = actor.held;
      if (held) {
        if (!homes.has(held.object)) homes.set(held.object, { parent: held.object.parent, place: held.object.position.clone() });
        const hand = u.hand('right');
        if (held.object.parent !== hand) hand.add(held.object);
        held.object.position.set(-0.12, -0.02, 0.12);
        held.object.rotation.set(Math.PI / 2, 0, 0);
        if (!handsBusy) u.carry(1);
      } else if (!handsBusy && seated > 0.5 && !walking) {
        u.restHands(seated);
      }
      if (!gaze && walking) {
        const yaw = who.rotation.y;
        gaze = who.position.clone().add(V(Math.sin(yaw) * 3, 1.5, Math.cos(yaw) * 3));
      }
      if (gaze) u.lookAt(gaze, 0.9);
    }
    for (const [object, home] of homes) {
      if (heldBy.has(object)) continue;
      if (object.parent !== home.parent) home.parent.add(object);
      object.position.copy(home.place);
      object.rotation.set(0, 0, 0);
    }
    // things that move on their own: a printer printing, a door opening
    for (const a of actions) {
      if (a.do === 'print') (things[a.what] ?? fail(`print: no printer '${a.what}'`)).userData.print?.(t, a.from, a.to, a.sheets ?? 6);
      if (a.do === 'open') (things[a.what] ?? fail(`open: nothing called '${a.what}'`)).userData.open?.(smooth((t - a.from) / Math.max(0.3, a.to - a.from)));
    }

    const shot = shots.filter((s) => s.from <= t).at(-1) ?? shots[0];
    const view = director.frame(shot, t);
    stage.shadowsAt?.(view.target.x, view.target.z);
    const fadeInFor = plan.fadeIn ?? 0.35;
    const fadeOutFor = plan.fadeOut ?? 0.6;
    stage.fade(Math.max(1 - clamp01(t / Math.max(0.01, fadeInFor)), clamp01((t - (seconds - fadeOutFor)) / Math.max(0.01, fadeOutFor))));
    stage.render();
  };
  return { stage, set, actors, things, shots };
}
