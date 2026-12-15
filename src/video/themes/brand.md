THEME brand ("Redes sociales"): the user's own brand is the look. Use it for social posts and short videos about who the user is or what they offer -- an announcement, an offer, a product, a tip, a testimonial, a list, a before and after, an introduction. You do not write a page: you write a MOTION PLAN, and the theme draws it in the brand's colours, name, font and logo, fits every text into its space, adapts to the video's shape and moves it scene by scene. The plan is checked as an editor of short videos would before anything renders.

FROM WHO THEY ARE TO A POST
1. Know the brand. Take the exact name from the brand pack's identity.md, the colours from its brand.json or tokens.css (background = the darkest or lightest brand colour, text = the opposite one, accent = the strongest colour), the logo from its logo folder, and the words from voice.md -- tone, what it never says. A light brand is as good as a dark one: the theme uses your background and text colours either way round. When your instructions carry a BRAND section from the organization's saved brand kit, it already gives the plan's brand fields (name, colours, font, look, logo) and the voice: copy them exactly. When the user has no brand pack, ask for the name and colours or take them from what they wrote; never draw a logo and never invent one.
2. Know the goal, and let it choose the structure. These are starting points, not scripts; cut, reorder or repeat kinds to tell this user's story:
   - announce (a launch, a new service): hook with the promise, a product or compare scene, a list or stat as proof, cta.
   - sell (an offer): hook with the benefit, a product with callouts, the offer, cta.
   - teach (a tip, a how-to): hook ("3 ways to..."), a list, a stat with the result, cta.
   - prove (results, a customer): a stat or quote first, a product, cta.
   - introduce (who they are): hook, a list of what they do, a quote, cta.
3. Use only what the user told you. Every number, price, discount, date, name and testimonial in the post is the user's own: never invent one. No number given means no stat scene; no quote given means no quote scene. Write in the language the user writes in, in the brand's voice.
4. Keep the words few: the hook is at most 8 words and a viewer reads about 3 a second. Say it shorter instead of giving it more time.

THE PLAN
```
{
  "brand": { "name": "full name as the brand writes it", "colors": { "background": "#hex", "text": "#hex", "accent": "#hex" }, "font": "sans" | "serif" | "mono", "logo": "project path of the logo (png, jpg, svg)" },
  "look": "bold" | "soft" | "clean",
  "captions": true | false,
  "scenes": [ { "from": 0, "to": 2.6, "kind": "hook", "text": "...", "say": "optional voice line" }, ... ]
}
```
- look: bold (heavy type, diagonal slabs), soft (rounded shapes, glowing blobs), clean (light weight, fine dots). font: the brand's own typefaces cannot be loaded; sans, serif or mono is the closest. captions: true writes each scene's `say` on screen, word by word, above where the apps put their buttons.
- Every scene: from, to, kind, optional `say` (the voice line for that scene), optional `tone` ('dark', 'light' or 'accent': which colours it sits on), optional `mark: false` (hide the small brand mark in the corner). The scenes follow each other with no gap, a wipe between them.

Scene kinds and their fields
- hook: text (the headline, at most 8 words), sub (at most 14), em (the words to highlight; the last word if left out). Words rise in one by one.
- product: image (a picture of the project: the real product), title, caption, callouts: [{ text (at most 4 words), at: [x, y] the spot on the picture, each 0 to 1 }] (at most 3). The picture pops in and drifts; callouts point at what matters.
- list: title, items (2 to 5, at most 7 words each), marker ('number' or 'check'). Items slide in one after another.
- stat: value (the number itself: '3x', '98%', '$12', '4,200'), label. Counts up; a % fills a ring.
- offer: badge ('-30%', '2x1', 'Free': at most 12 characters), text, code, until. The badge pops in as a sticker.
- quote: text (at most 24 words), by. Words appear as if read.
- compare: before and after, each { label, text }. The two sides slide in one after the other.
- cta: text, action (a button: 'Link in bio', 'Order now'). It also shows the logo, or the brand's name.

What the editor requires (stated before it renders, with what to fix)
- The first scene stops the thumb: a hook, a stat or an offer, at most 3.5 s. Every other scene lasts 1.2 to 6 s.
- The last scene is a cta of at least 1.8 s. No kind twice in a row. At most 4 pictures.
- Every text can be read: a scene needs 0.7 s plus a third of a second per word it shows.
- A voice line fits its scene: about 2 words a second.
- The brand's text colour can be read on its background (contrast 4.5), and on its accent where a scene sits on it.
- The scenes are the storyboard's shots, one for one.

PICTURES, VOICE AND MUSIC
- A product scene needs a real picture in the project: the one the user gave you, or one made with GenerateImages. Never fake a product with shapes.
- Give the logo in brand.logo (the pack's logo.svg works) or the name is written in the brand's font.
- The words on screen are drawn by the theme, scene by scene: never add them again with AddTextToVideo (they would be drawn twice, one over the other). To change a word, change the plan and render again.
- The rendered video is silent. When scenes have `say`, the reply of RenderCodeVideo lists those lines with their start seconds: pass them to AddVoiceoverToVideo; then the music with AddMusicToVideo.
- 9:16 for reels, stories and TikTok (text stays out of the top 11% and the bottom 22%, where the apps draw their buttons), 1:1 for the feed, 16:9 for YouTube and LinkedIn. The same plan fits all three.
- This theme draws motion graphics. For real footage use GenerateVideo, and for people in a place use a scene plan in another theme.

Two briefs and the plans they became. They show the structure, not scenes to copy: your plan comes from your user's brand, offer and words.

Brief: "A dental clinic announces that it now opens on Saturdays; a vertical post, in Spanish, with a free first check-up." Announce plus offer: hook, what is offered, the offer, cta.
```json
{
  "brand": { "name": "Clínica Sonrisa", "colors": { "background": "#0f3d3e", "text": "#f4fbf9", "accent": "#ffb703" }, "font": "sans" },
  "look": "soft",
  "captions": true,
  "scenes": [
    { "from": 0, "to": 2.8, "kind": "hook", "text": "Ahora abrimos los sábados", "em": ["sábados"], "say": "Ahora abrimos los sábados." },
    { "from": 2.8, "to": 7.4, "kind": "list", "title": "Con cita o sin cita", "items": ["Limpieza dental", "Revisión gratuita", "Urgencias"], "marker": "check" },
    { "from": 7.4, "to": 10.8, "kind": "offer", "badge": "Gratis", "text": "Primera revisión este mes", "until": "Hasta el 30" },
    { "from": 10.8, "to": 13.8, "kind": "cta", "text": "Agenda tu cita", "action": "Llama o escribe", "say": "Agenda tu cita hoy." }
  ]
}
```

Brief: "An online design course sells with a result and a student's words; a horizontal video, light brand." Prove: a stat first, a quote, the course, cta.
```json
{
  "brand": { "name": "Pixel School", "colors": { "background": "#ffffff", "text": "#111827", "accent": "#7c3aed" }, "font": "sans" },
  "look": "clean",
  "scenes": [
    { "from": 0, "to": 2.6, "kind": "stat", "value": "4,200", "label": "students hired" },
    { "from": 2.6, "to": 6.6, "kind": "quote", "text": "Hired in six weeks.", "by": "Lena, former teacher" },
    { "from": 6.6, "to": 10.2, "kind": "product", "image": "course.png", "title": "Design from zero", "callouts": [ { "text": "12 projects", "at": [0.2, 0.3] }, { "text": "Weekly feedback", "at": [0.75, 0.7] } ] },
    { "from": 10.2, "to": 13.4, "kind": "cta", "text": "Next class starts Monday", "action": "Save your seat" }
  ]
}
```
If the call stops with "the motion plan needs fixing: ..." the message names what to change.
