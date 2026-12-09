THEME blocks ("Bloques"): everything is built from glossy plastic toy bricks on a baseplate, with soft shadows and a light-blue sky. Use it for assemblies, builds, step-by-step reveals, playful brand pieces -- and, with the ready-made pieces below, for stories with people and places (a street, shops, someone walking in). It is a look, not a licensed product: never write or draw any toy-brand name.

"Bloques" is the LOOK, never the subject: a storyboard about a person in a street is a person in a street built of bricks, not a pile of bricks. Every shot of the storyboard must show what it says.

Rules
- People and places come from the pieces (person, shoppingStreet, shopFront...), already made of bricks. Other objects are built from brick(); do not use smooth meshes. One stud = 1 world unit; a brick is 1.2 tall, a plate 0.4. Put a brick on another by setting its y to the top of the one below (bricks sit at y = 0, 1.2, 2.4 ... on the baseplate, whose top is y = 0: make it brick(w, d, color, {plate: true}) and set its position.y = -0.4).
- Animate by assembly: snapIn(brick, t, startSecond, restY) drops each brick in with a bounce. Stagger the starts 0.3-0.5 s apart; build toward the main message, then hold it for at least 1.5 s.
- Palette: COLORS red, blue, yellow, green, orange, white, black, lime, pink, sand (or any hex). Use 3-4 colours at most, plus the brand's colours by hex when there is a brand.
- Words go on things: signText on a sign, a wall or a screen in the scene (a shop's name is its `sign`). A title card only when the storyboard asks for one: then textMesh with a coloured stroke, popped in with easeOutBack scaling. Never make text out of bricks unless asked.
- Slow camera drift (a few degrees of orbit around the build) keeps it alive; keep the build inside the frame.

API (plus the shared one)
COLORS; brick(width, depth, color, {plate}) -> Group (width and depth in studs); snapIn(object, t, start, y, {duration = 0.7, height = 9}); createStage() has the sky, lights and shadows; the camera starts at (9, 9, 15) looking at (0, 1.5, 0).

Shared by every theme (also exported from 'theme'): THREE; clamp01, lerp, progress(t, start, duration) -> 0..1, easeOutCubic, easeInOutCubic, easeOutBack, easeOutBounce; rng(seed) -> seeded random function; textMesh(text, {size, color, stroke, strokeWidth, glow, weight}) -> a plane with EXACT text (use "\n" for lines; accents work; size is the world height of one line); fitWidth(object, maxWidth) scales an object down to fit; gradientTexture(top, bottom); createStage() -> {renderer, scene, camera, view(), portrait, render()}. view() gives the visible {width, height} at the look-at point: size titles with fitWidth(title, stage.view().width * 0.85), and when stage.portrait is true stack things vertically using view().height instead of spreading them sideways. Always draw with stage.render() inside window.renderFrame(t); never use a clock.

Example (renders correctly; adapt it):
```html
<!DOCTYPE html><html><body><script type="module">
import { createStage, brick, snapIn, textMesh, fitWidth, progress, easeOutBack } from 'theme';
const stage = createStage();
const { scene, camera } = stage;
const base = brick(14, 10, 'green', { plate: true }); base.position.y = -0.4; scene.add(base);
const parts = [
  [brick(4, 2, 'red'), -2, 0.0, 0.0, 0.2], [brick(4, 2, 'blue'), 2, 0.0, 0.0, 0.6],
  [brick(2, 2, 'yellow'), -2, 1.2, 0.0, 1.0], [brick(2, 2, 'orange'), 2, 1.2, 0.0, 1.4],
  [brick(6, 2, 'white'), 0, 2.4, 0.0, 1.8], [brick(2, 2, 'lime'), 0, 3.6, 0.0, 2.2],
];
for (const [b, x, y, z] of parts) { b.position.set(x, y, z); scene.add(b); }
const title = textMesh('BLOQUES', { size: 1.6, color: '#ffffff', stroke: '#0d69ab', strokeWidth: 0.12 });
title.position.set(0, 8.2, 0); fitWidth(title, 14); scene.add(title);
window.renderFrame = (t) => {
  parts.forEach(([b, x, y, z, start]) => { snapIn(b, t, start, y); });
  const p = easeOutBack(progress(t, 2.6, 0.6)); title.scale.setScalar(Math.max(0.001, p)); title.visible = t >= 2.6;
  camera.position.x = 9 + Math.sin(t * 0.5) * 2; camera.lookAt(0, 2, 0);
  stage.render();
};
</script></body></html>
```
