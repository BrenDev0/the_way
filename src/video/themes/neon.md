THEME neon ("Neón retro"): dark synthwave night with a glowing grid floor, a striped sun, stars and neon wireframe objects with a soft glow. Use it for tech, music, nightlife, gaming, launches and anything that should feel electric.

Rules
- Objects are neonObject(geometry, color): a dark solid with glowing edges. Keep geometry low-poly (icosahedron detail 0-1, box, octahedron, torus with 4-6 radial and 16-24 tubular segments): every edge becomes a glowing tube, so a dense mesh is slow and noisy.
- Palette: pink, cyan, purple, yellow with a dark background; at most two neon colours per scene plus white text.
- Scene recipe: stars(), sun() near the horizon behind the subject, grid() on the floor updated every frame (floor.userData.update(t)), the hero object floating above it, text above.
- Text: words on things go on signText, which glows here (a shop's name is its `sign`, its colour signTextColor); neonText(text, color) only for a title card the storyboard asks for. Short, large, high contrast.
- With the ready-made pieces below the scene can be a night street of glowing shop fronts, with people outlined in light.
- Pulse things to the beat with pulse(t, bpm) (0..1 spike): scale, glow, colour.
- Keep the subject clear of the sun's centre so the text and the subject stay readable.

API (plus the shared one)
COLORS pink, cyan, purple, yellow, orange, blue, green, white; neonObject(geometry, color, {radius = 0.04, glowSize = 0, fill = true}); neonText(text, color, {size}); glow(color, size, intensity) -> additive sprite; grid({color, size, divisions, speed, y}) (call .userData.update(t) every frame); sun({top, bottom, radius}); stars(count, {seed}); pulse(t, bpm). The camera starts at (0, 4, 13) looking at (0, 4.5, 0); the floor is at y = 0.

Shared by every theme (also exported from 'theme'): THREE; clamp01, lerp, progress(t, start, duration) -> 0..1, easeOutCubic, easeInOutCubic, easeOutBack, easeOutBounce; rng(seed) -> seeded random function; textMesh(text, {size, color, stroke, strokeWidth, glow, weight}) -> a plane with EXACT text (use "\n" for lines; accents work; size is the world height of one line); fitWidth(object, maxWidth) scales an object down to fit; gradientTexture(top, bottom); createStage() -> {renderer, scene, camera, view(), portrait, render()}. view() gives the visible {width, height} at the look-at point: size titles with fitWidth(title, stage.view().width * 0.85), and when stage.portrait is true stack things vertically using view().height instead of spreading them sideways. Always draw with stage.render() inside window.renderFrame(t); never use a clock.

Example (renders correctly; adapt it):
```html
<!DOCTYPE html><html><body><script type="module">
import { createStage, neonObject, neonText, grid, sun, stars, glow, pulse, THREE, progress, easeOutBack } from 'theme';
const stage = createStage();
const { scene, camera } = stage;
scene.add(stars());
const s = sun({ radius: 16 }); s.position.set(0, 14, -70); scene.add(s);
const floor = grid({ color: 'pink' }); scene.add(floor);
const side = grid({ color: 'cyan', y: 0.01, size: 120, divisions: 60 }); side.visible = false;
const core = neonObject(new THREE.IcosahedronGeometry(2.4, 0), 'cyan', { glowSize: 12 }); core.position.y = 3.4; scene.add(core);
const ring = neonObject(new THREE.TorusGeometry(4, 0.01, 4, 24), 'pink', { fill: false }); ring.position.y = 3.4; scene.add(ring);
const title = neonText('NEÓN RETRO', 'pink', { size: 1.6 }); title.position.set(0, 8.6, 0); scene.add(title);
const sub = neonText('synthwave', 'cyan', { size: 0.8 }); sub.position.set(0, 7.1, 0); scene.add(sub);
window.renderFrame = (t) => {
  floor.userData.update(t);
  core.rotation.y = t * 0.9; core.rotation.x = t * 0.5; core.scale.setScalar(1 + pulse(t, 100) * 0.12);
  ring.rotation.x = t * 0.7; ring.rotation.z = t * 0.3;
  title.visible = t >= 0.8; title.scale.setScalar(Math.max(0.001, easeOutBack(progress(t, 0.8, 0.5))));
  sub.visible = t >= 1.6;
  stage.render();
};
</script></body></html>
```
