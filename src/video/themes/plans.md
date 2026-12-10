SCENE PLANS -- the way to make a scene with places and people. Pass `plan` (not html) to DrawStoryboard and RenderCodeVideo, with the theme. You describe the set, who is in it, what they do second by second and the shots; the theme builds it from tested pieces, moves everyone, and a director frames each shot in the video's shape (vertical or horizontal) with a slow camera move and a little hand-held life. Write html only for what no plan can show (charts, abstract motion graphics, title cards).

FROM THE CLIENT'S BRIEF TO A PLAN. The scene is the client's story, never one of the examples below. Read the brief for the one thing the viewer should remember (a service, an offer, a feeling), then:
1. Place -- where would this happen? Use the set that is that kind of place (a shop, a reception, a café, an office, a studio, a street). When none is, use `room` and furnish it from props: a classroom, a clinic room, a workshop, a gym corner, a living room are a table, chairs, a sofa, a shelf, a screen and a few plants. Any prop you place can be walked to or sat at by its id.
2. People -- who is in it (a customer and the person who serves them, a teacher and a student, a team), and their shirt colours from the brand.
3. Beats -- write the story as 4-6 beats of one sentence each (arrives, is greeted, is shown the thing, receives it, reacts). A beat is one action and one shot.
4. Actions -- pick the verb that tells each beat (walk, talk, point at the screen, give the thing, laugh). Everyone always does something.
5. Shots -- one per beat, opening wide, going closer as it gets personal, ending on the brand.
WHEN THE USER ASKS FOR A CHANGE (a colour, a size, someone doing something else, a different place or camera): the change is real only when the PLAN changes, because the pictures are drawn from the plan. Find the field that carries it (colours: set.paint, paints, set.sign, an actor's look; movement: actions; framing: shots), change it, redraw, and look at the new pictures to confirm it shows. If no field carries it, say so to the user and offer the closest thing that exists; never write it into the script text alone and never report it as done. DrawStoryboard warns when the new pictures are identical to the last.
When a beat needs something no piece can show (a product that is not a box, a chart, an app screen, a logo animation), do not fake it with the closest piece: put the words on a screen or sign, or make that moment a separate html video. When no set matches the place, build it with `room`; never bend the story to fit a set.

```json
{
  "set": { "kind": "shop", "brand": "Morning Loaf" },
  "actors": [ { "id": "ana", "at": "clerk", "look": { "shirt": "#2b6bff", "hair": "#3b2a20" } } ],
  "props": [ { "id": "cup", "kind": "mug", "at": [0.4, 1.05, -1.8] } ],
  "actions": [ { "do": "talk", "who": "ana", "from": 0, "to": 4 } ],
  "shots": [ { "from": 0, "to": 3, "type": "wide", "move": "pushIn" } ]
}
```

Sets (set.kind) and their named spots -- places to put people and send them:
- shop { brand }: shelves of goods along the back wall, a counter with a screen, a display table with boxes, a window, the brand over the counter. Spots: clerk (behind the counter), customer (in front of it), browse (at the display), door, center. Things: counter, register, shelf, display, sign, door.
- reception { brand }: a long desk with a screen and a stack of forms, a waiting area with a sofa and a low table, plants, a clock, the brand on the wall. Spots: reception (behind the desk), visitor (in front of it), wait1, wait2 (seats on the sofa), door, center. Things: desk, forms, sofa, table, shelf, sign, door.
- cafe { brand }: counter with a coffee machine, three small tables with two chairs each, hanging lights. Spots: barista (behind the counter), order (in front of it), table1a, table1b, table2a, table2b, table3a, table3b (seats), door, center. Things: counter, coffee, sign, shelf, door.
- office { brand }: three desks with screens and laptops, a copier against the back wall, shelf, plants, window, clock. Spots: desk1, desk2, desk3 (seats), printer (standing at the copier), window, door, center. Things: printer, sign, shelf, door.
- podcastStudio { brand, options: { people: 1|2|3 } }: a recording room -- desk with microphones on arms, screens with waveforms, sound panels, the brand lit on the wall, an on-air light, shelf, plants. Spots: host, guest (guest2 with 3 people) -- seats at the desk --, center, door. Things: desk, sign, onAir, panels, shelf, plant, lamp, mic1, mic2, chair1, chair2, door.
- room { brand, options: { width, depth } }: an empty room with a door, to furnish with props. Spots: center, back, front, left, right (the middle of each side), door. Things: sign, door, and everything you add.
- Colours: set.paint { "wall": "#hex", "floor": "#hex", "wood", "cloth", "metal", "trim", "leaves", "goods" } recolours every part of that material in the set (walls, floor, furniture); paints [{ "of": "counter", "wood": "#hex" }] recolours one thing; a prop takes the same paint. People's shirt, pants, hair, skin and shoes are their look.
- Any set but the street: the brand sign is a dark board with white letters unless the plan says otherwise. For the brand's colours or a livelier sign give set.sign: { "background": "#ff8a00", "color": "#2b1700", "border": "#ffd9a0" } (hex colours, each optional). When the user asks for a different colour or look of the sign, change set.sign: rewriting the script text alone changes nothing on screen.
- street { shops: [{ sign, side: 'left'|'right' }] }: the shopping street. Spots: start, startRight, and for each shop n: shopN, shopNDoor, shopNInside. Things: shopN.
A place is a spot's name, the id of a thing, or [x, z] in metres (the room's middle is [0, 0], its back wall is toward -z, the camera side +z). A thing's id as a place means its seat if it is a chair, stool or sofa, and the floor in front of it for anything else ("walk to the counter", "sit at the chair", "stand at the shelf").

actors: { id, at: place, yaw: degrees (optional; a spot already faces the right way), look: { shirt, pants, skin, hair, shoes, height }, headphones: colour }. Someone placed on a seat sits.

props (extra things): { id, kind, at | wall: 'back'|'left'|'right' with along (metres from that wall's left end) and height, yaw, text, options }; `at` may be [x, y, z] to put something on a surface (a laptop on a table: y = 0.75, a counter: y = 1.05). Kinds: table, desk, chair, stool, sofa, counter, shelf, plant, floorLamp, pendantLight, rug, monitor (options.content: 'waveform'|'chart'|'code'|'text'|exact words), laptop, microphone, mug, acousticPanels, wallSign (text: exact words), poster (text optional), onAirLight, clock, box, paperStack, printer, coffeeMachine, door, window.

actions -- { do, who, from, to, ... } in seconds; they blend in and out, several at once is fine:
- talk { at?: who they talk to } -- mouth and hands move. listen -- small nods, hands at rest. conversation { between: [ids], turn: seconds each } -- they take turns talking and look at each other (the easiest way to fill a dialogue).
- nod, laugh, wave. point { at }, look { at }, reach { at } -- at: a person, a thing, a place or [x, z].
- type -- hands on the keyboard. sit / stand -- on the seat they are at or walk to.
- walk { dest: place, via: [places] } -- stands up first if seated; the walk takes from..to. After it they face the spot's way. A walk is at most about 2 m a second: give it the time it needs (10 m takes 5 s or more) or they arrive late and jump. Walking to a seat does not sit them: follow it with sit.
- pickUp { what } -- reaches for the thing and carries it from then on. give { who, at: person, what? } -- who hands what they carry (or `what`) to the person at, halfway through from..to; the receiver carries it from then on. print { what: printer, sheets } -- a copier prints sheets into its tray from..to. open { what } -- opens something that opens.
Give everyone something to do the whole time someone sees them: a person with no action stands like a statue.

shots -- { from, to, type, of, over, move, side: 'left'|'right' }. They cover the video end to end with no gaps, and they are the storyboard's shots one for one.
- types: wide (the whole set), twoShot (the people together), medium (waist up), closeUp (a face), reaction (a face listening), overShoulder (of the speaker, over the listener's shoulder: over), insert (a close look at a thing: of a prop), follow (with someone who walks), orbit (circling them), high (from above), sign (the brand's sign: of 'sign').
- of: a person, a thing, or a list (the frame holds them all; leave it out for everyone). An insert is for things that stay where they are (a screen, a sign, a machine); while something is being carried or handed over, frame the people holding it (medium or twoShot of both).
- moves: pushIn (default), pullOut, truckLeft, truckRight, orbitLeft, orbitRight, rise, fall, static.
- The director finds an angle where nothing blocks the subject; you choose what the shot is of and why.

How an editor cuts it (the plan is checked against this before anything renders): a new shot at least every 3.5 s and none longer than 4.5 s (6 s for follow and orbit); never the same framing of the same subject twice in a row; everyone in the scene is on screen at least once. Start wide to show the place, go closer as it gets personal, cut to the listener's reaction, an insert on the thing that matters, and end on the brand. In 9:16 prefer medium, closeUp, overShoulder and reaction; wide shots read small.

Two briefs and the plans they became. They show the method, not scenes to reuse: your brief gives different places, people and beats.

Brief: "Little Steps Tutoring wants a warm 16:9 clip of a tutor helping a child." No set is a classroom, so a furnished room: a table with a laptop, two chairs, the people seated by the chairs' ids. Beats: they talk, she points at the screen, he types, they laugh, the brand.
```json
{
  "set": { "kind": "room", "brand": "Little Steps Tutoring" },
  "props": [
    { "id": "table", "kind": "table", "at": [0, 0, -1.6] },
    { "id": "laptop", "kind": "laptop", "at": [-0.2, 0.75, -1.6], "options": { "content": "text" } },
    { "id": "tutorSeat", "kind": "chair", "at": [-0.5, 0, -2.45] },
    { "id": "studentSeat", "kind": "chair", "at": [-0.5, 0, -0.75], "yaw": 180 },
    { "id": "plant", "kind": "plant", "at": [3.4, 0, -3.0] },
    { "id": "chart", "kind": "poster", "wall": "right", "along": 3.0, "height": 1.4 }
  ],
  "actors": [
    { "id": "sofia", "at": "tutorSeat", "look": { "shirt": "#7a5cff", "hair": "#2a1b12" } },
    { "id": "dani", "at": "studentSeat", "look": { "shirt": "#ffb23d", "hair": "#14121c", "height": 1.45 } }
  ],
  "actions": [
    { "do": "conversation", "between": ["sofia", "dani"], "from": 0, "to": 6.6, "turn": 2.2 },
    { "do": "point", "who": "sofia", "at": "laptop", "from": 2.0, "to": 3.2 },
    { "do": "type", "who": "dani", "from": 3.4, "to": 5.0 },
    { "do": "laugh", "who": "dani", "from": 6.6, "to": 8.2 },
    { "do": "laugh", "who": "sofia", "from": 6.8, "to": 8.4 }
  ],
  "shots": [
    { "from": 0, "to": 2.8, "type": "wide", "move": "pushIn" },
    { "from": 2.8, "to": 4.4, "type": "insert", "of": "laptop", "move": "pushIn" },
    { "from": 4.4, "to": 6.0, "type": "overShoulder", "of": "sofia", "over": "dani", "move": "truckRight" },
    { "from": 6.0, "to": 7.8, "type": "reaction", "of": "dani", "move": "pushIn" },
    { "from": 7.8, "to": 10, "type": "sign", "of": "sign", "move": "pullOut" }
  ]
}
```

Brief: "Morning Loaf opens at 6 now; a 9:16 clip for their feed." A bakery is a shop. The thing that matters is the loaf, so a box stands in for it on the counter, and the beat is handing it over. Beats: the customer comes in, is greeted, orders, is given the loaf, is happy, the brand.
```json
{
  "set": { "kind": "shop", "brand": "Morning Loaf" },
  "props": [ { "id": "loaf", "kind": "box", "at": [2.8, 1.05, -1.8], "options": { "width": 0.35, "height": 0.15, "depth": 0.25 } } ],
  "actors": [
    { "id": "noa", "at": "clerk", "look": { "shirt": "#ffffff", "hair": "#2a1b12" } },
    { "id": "ben", "at": "door", "look": { "shirt": "#3d8bff", "hair": "#14121c", "skin": "#a8693f" } }
  ],
  "actions": [
    { "do": "walk", "who": "ben", "dest": "customer", "from": 0, "to": 2.4 },
    { "do": "wave", "who": "noa", "from": 1.0, "to": 2.2 },
    { "do": "conversation", "between": ["noa", "ben"], "from": 2.4, "to": 4.6, "turn": 1.5 },
    { "do": "pickUp", "who": "noa", "what": "loaf", "from": 4.4 },
    { "do": "give", "who": "noa", "at": "ben", "from": 5.2, "to": 6.2 },
    { "do": "laugh", "who": "ben", "from": 6.4, "to": 7.8 },
    { "do": "nod", "who": "noa", "from": 6.4, "to": 7.6 }
  ],
  "shots": [
    { "from": 0, "to": 2.8, "type": "wide", "move": "pushIn" },
    { "from": 2.8, "to": 4.6, "type": "closeUp", "of": "noa", "move": "pushIn" },
    { "from": 4.6, "to": 6.4, "type": "medium", "of": ["noa", "ben"], "move": "pushIn" },
    { "from": 6.4, "to": 8.2, "type": "reaction", "of": "ben", "move": "pushIn" },
    { "from": 8.2, "to": 10, "type": "sign", "of": "sign", "move": "pullOut" }
  ]
}
```
If the scene stops with "scene plan: ..." the message names what was wrong and the names that exist.
