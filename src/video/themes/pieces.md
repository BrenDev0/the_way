READY-MADE PIECES (every theme; import them from 'theme'). Build places and people from these, not from boxes of your own: they are tested, drawn in this theme's look, and fast enough to render. Invent geometry only for what no piece covers, and then keep it simple.

World: 1 unit is about a metre; the ground is y = 0 (pavements are 0.18 high: stand people on them with y = 0.18, which walkPath does); a street runs along z and walking "forward" down it is toward -z.

Places
- shoppingStreet({ length = 60, shops: [{ sign, side: 'left'|'right', at, signColor, signTextColor, wall, awning, door: 'left'|'right', width = 7 }], seed }) -> { group, street, shops, fronts }. A road with pavements and a row of shops down each side, every one with a lit window of goods to look into, a door and a sign. The shops you list are placed with their middle at z = at (e.g. -22), in order, and come back in `shops`; the others carry a picture on their sign, never words. Nothing stands in front of a listed shop. street.userData.walkX is the middle of a pavement (x = -walkX on the left, +walkX on the right).
- shopFront({ width = 6, sign, icon, signColor, signTextColor, wall, awning, floors = 2, door, display = 'goods' | function(group, {left, right, bottom, top, depth}) }) -> a shop's ground floor, the floors above it, and a room behind it. Its userData: open(0..1) swings the door into the room; at('entrance') is where to stand in front of the door, at('threshold') the doorway, at('inside') a spot in the room, at('signCenter') and at('windowCenter') -- all world positions, ready for walkPath and the camera.
- street({ length, roadWidth, sidewalk }), building({ width, floors, depth, wall }), tree(), lampPost(): to build a place of your own.

Words in the world
- signText(text, { width, height, background, color, border }) -> a board with the exact words, as large as they fit, lit and seen in perspective like everything else. Put it ON something: a shop's sign (shopFront's `sign` already does this), a window, a screen, a poster on a wall. This is how every word gets into a scene. A floating title (textMesh) only when the storyboard asks for a title card.

People
- person({ shirt, pants, skin, hair, shoes, height = 1.75, headphones }) -> a figure standing at its feet, facing +z, with jointed arms and legs and a face. Its userData, called every frame after reset(): pose(phase, amount) walks (walkPath does it for you), sit(amount, seatHeight), talk(t, energy), listen(t, amount), nod(t, amount), laugh(t, amount), wave(t, amount), point(worldPoint, amount), reach(worldPoint, amount), type(t, amount), carry(amount), restHands(amount), lookAt(worldPoint, amount 0..1); eyes(), chest() and hand('left'|'right') give world positions and the hand to attach things to.
- Indoors: podcastStudio, office, cafe, shop, reception, room({ width, depth }) and the props a scene plan uses (table, desk, chair, sofa, counter, shelf, plant, monitor, laptop, microphone, mug, acousticPanels, wallSign(text), poster, onAirLight, clock, printer, coffeeMachine...) are exported from 'theme' too, with the same options as in a plan.
- walkPath(who, t, [[x, z], ...], { start = 0, speed = 1.3 }) walks them along the points from second `start`, facing the way they go, feet in step with the ground; before `start` they stand at the first point and after the end at the last. It returns { x, z, done }. To stop and walk on, call it twice with two paths and two starts (see the example). A normal walk is 1.2-1.8 units a second.

Camera (call one of these every frame, before stage.render())
- followPose(who, { back, up, side, ahead, lookUp }) -> { position, target } behind/beside someone, looking ahead of them; side > 0 is their right.
- cameraPath(camera, t, [{ t, position, target }, ...]) eases from key to key. A position or target may be a function of t -- () => followPose(hero, ...).position -- to keep following someone who moves.
- aim(camera, { position, target }) sets it directly.
- stage.fade(0..1, colour) fades the picture to a colour (closing(t, end, duration) gives 0 -> 1 over the last `duration` seconds before `end`). stage.shadowsAt(x, z) keeps the shadows on the action in a long scene (themes without shadows ignore it).

Shots that work in a 9:16 frame: tracking someone from the street side, a little ahead of them (followPose with side 3-4, back ~2); a wide shot of a shop front from across the street; a push in on a sign; following someone through a door. Keep the person at least a fifth of the frame's height when they matter, and the words of a sign at least a tenth of its width.

Example -- a person walks down a shopping street looking in the windows, stops at a shop, the door opens and they go in (renders correctly in every theme; adapt it):
```html
<!DOCTYPE html><html><head></head><body><script type="module">
import { createStage, shoppingStreet, person, walkPath, followPose, cameraPath, closing, THREE } from 'theme';
const stage = createStage({ fov: 50 });
const { scene, camera } = stage;
const town = shoppingStreet({ length: 50, shops: [{ sign: 'Soullens Studios', side: 'left', at: -22 }] });
scene.add(town.group);
const studio = town.shops[0];
const walkX = -town.street.userData.walkX;
const hero = person();
scene.add(hero);
const entrance = studio.userData.at('entrance'), threshold = studio.userData.at('threshold');
const inside = studio.userData.at('inside'), sign = studio.userData.at('signCenter');
const route = [[walkX, 8], [walkX, entrance.z], [entrance.x, entrance.z], [threshold.x, threshold.z], [inside.x, inside.z]];
window.renderFrame = (t) => {
  walkPath(hero, t, route.slice(0, 3), { speed: 1.75 });                  // 0-6 s: walks to the door
  if (t < 6.2) hero.userData.lookAt([-12, 1.6, hero.position.z - 2], 0.5 + 0.5 * Math.sin(t * 1.6)); // glances at the windows
  else hero.userData.lookAt(sign, 1 - closing(t, 7.4, 0.6));              // looks up at the sign
  studio.userData.open(THREE.MathUtils.smoothstep(t, 6.4, 7.3));          // the door opens
  if (t > 7.3) walkPath(hero, t, route.slice(2), { start: 7.3, speed: 1.5 }); // and in she goes
  const track = { back: 2.2, up: 2.3, side: 3.4, ahead: 1.0 };
  cameraPath(camera, t, [
    { t: 0, position: () => followPose(hero, track).position, target: () => [hero.position.x - 0.8, 1.4, hero.position.z - 1.2] },
    { t: 5.3, position: () => followPose(hero, track).position, target: () => [hero.position.x - 0.8, 1.4, hero.position.z - 1.2] },
    { t: 6.8, position: [entrance.x + 6.4, 2.4, (entrance.z + sign.z) / 2 + 1.2], target: [sign.x, 2.1, (entrance.z + sign.z) / 2] },
    { t: 8.2, position: [entrance.x + 4.6, 2.1, (entrance.z + sign.z) / 2 + 0.6], target: () => [hero.position.x, 1.7, (hero.position.z + sign.z) / 2] },
    { t: 10, position: [threshold.x + 3.4, 2.0, threshold.z + 0.4], target: [inside.x, 1.4, inside.z] },
  ]);
  stage.shadowsAt(hero.position.x + 4, hero.position.z - 6);
  stage.fade(closing(t, 10, 0.7));
  stage.render();
};
</script></body></html>
```
