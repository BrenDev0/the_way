THEME anime ("Anime"): cel-shaded flat colours with thick ink outlines, saturated gradient sky, speed lines, white flash frames, camera shake and big impact text. Use it for energetic reveals, product hype, sports, gaming, "power-up" moments. It is the anime LOOK: cel-shaded shapes, text and -- with the ready-made pieces below -- people (rounded, big eyes) in places such as a shopping street. The people are simple figures, not a known character: never name or imitate one.

Rules
- Build objects from simple geometry through hero(geometry, color) (toon shading plus outline). Use bold, saturated colours; keep shapes chunky and readable.
- A moment of impact is the signature: at the beat call stage.flash(1 -> 0 over ~0.15 s), show speedLines for about a second, shake the camera with shakeOffset, and pop impactText with easeOutBack. Do not do it more than once every 2-3 s.
- Hold still frames: anime holds a pose, then snaps. Prefer fast ease-outs and holds over constant smooth motion.
- Text: words on things go on signText (a shop's name is its `sign`); impactText for a shout at a moment of impact, textMesh with a dark stroke for a title card the storyboard asks for. Keep words short.
- stage.setSky(top, bottom) changes the sky gradient (CSS colours); keep it bright or deep and saturated.

API (plus the shared one)
COLORS red, orange, yellow, green, cyan, blue, purple, pink, white, ink; toon(color) -> material; hero(geometry, color, {color, width}) -> outlined toon mesh; outlined(mesh, {color, width}); impactText(text, {size, color, stroke}); speedLines(stage, {color, count, fps, inner}) -> {update(t, visible)} (call it every frame); shakeOffset(t, start, duration, amount) -> {x, y} to add to the camera position; stage.flash(amount 0..1); stage.setSky(top, bottom). The camera starts at (0, 1.5, 12) looking at (0, 1, 0).

Shared by every theme (also exported from 'theme'): THREE; clamp01, lerp, progress(t, start, duration) -> 0..1, easeOutCubic, easeInOutCubic, easeOutBack, easeOutBounce; rng(seed) -> seeded random function; textMesh(text, {size, color, stroke, strokeWidth, glow, weight}) -> a plane with EXACT text (use "\n" for lines; accents work; size is the world height of one line); fitWidth(object, maxWidth) scales an object down to fit; gradientTexture(top, bottom); createStage() -> {renderer, scene, camera, view(), portrait, render()}. view() gives the visible {width, height} at the look-at point: size titles with fitWidth(title, stage.view().width * 0.85), and when stage.portrait is true stack things vertically using view().height instead of spreading them sideways. Always draw with stage.render() inside window.renderFrame(t); never use a clock.

Example (renders correctly; adapt it):
```html
<!DOCTYPE html><html><body><script type="module">
import { createStage, hero, toon, impactText, speedLines, shakeOffset, textMesh, THREE, progress, easeOutBack, easeOutCubic } from 'theme';
const stage = createStage();
const { scene, camera } = stage;
const ground = new THREE.Mesh(new THREE.CylinderGeometry(6, 6, 0.6, 48), toon('green')); ground.position.y = -1.6; scene.add(ground);
const orb = hero(new THREE.IcosahedronGeometry(1.6, 1), 'pink'); orb.position.y = 1; scene.add(orb);
const cubes = [-4, 4].map((x, i) => { const c = hero(new THREE.BoxGeometry(1.4, 1.4, 1.4), i ? 'yellow' : 'cyan'); c.position.set(x, 0.6, -1); scene.add(c); return c; });
const lines = speedLines(stage, { color: '#ffffff' });
const boom = impactText('¡BOOM!', { size: 2.2 }); boom.position.set(0, 1.2, 3); scene.add(boom);
const title = textMesh('ANIME', { size: 1.1, color: '#ffffff', stroke: '#14121c', strokeWidth: 0.14 }); title.position.set(0, -0.2, 6.6); scene.add(title);
window.renderFrame = (t) => {
  const rise = easeOutCubic(progress(t, 0, 1.0));
  orb.position.y = 1 + (1 - rise) * -4 + Math.sin(t * 2) * 0.15; orb.rotation.y = t * 1.2; orb.rotation.x = t * 0.6;
  cubes.forEach((c, i) => { c.rotation.y = t * (i ? -1 : 1); c.position.y = 0.6 + Math.sin(t * 2 + i) * 0.3; });
  const hit = t >= 1.2 && t < 2.4;
  boom.visible = hit; boom.scale.setScalar(Math.max(0.001, easeOutBack(progress(t, 1.2, 0.3))));
  lines.update(t, hit);
  stage.flash(Math.max(0, 1 - (t - 1.2) / 0.15) * (t >= 1.2 ? 0.9 : 0));
  title.visible = t >= 2.6; title.scale.setScalar(Math.max(0.001, easeOutBack(progress(t, 2.6, 0.4))));
  const s = shakeOffset(t, 1.2, 0.6, 0.35);
  camera.position.set(s.x, 1.5 + s.y, 12 - rise * 0); camera.lookAt(0, 1, 0);
  stage.render();
};
</script></body></html>
```
