SCENE PLANS -- the way to make a scene with places and people. Pass `plan` (not html) to DrawStoryboard and RenderCodeVideo, with the theme. You describe the set, who is in it, what they do second by second and the shots; the theme builds it from tested pieces, moves everyone, and a director frames each shot in the video's shape (vertical or horizontal) with a slow camera move and a little hand-held life. Write html only for what no plan can show (charts, abstract motion graphics, title cards).

```json
{
  "set": { "kind": "podcastStudio", "brand": "Soullens Studios" },
  "actors": [ { "id": "ana", "at": "host", "look": { "shirt": "#2b6bff", "hair": "#3b2a20" } } ],
  "props": [ { "id": "cup", "kind": "mug", "at": [0.4, -0.3] } ],
  "actions": [ { "do": "talk", "who": "ana", "from": 0, "to": 4 } ],
  "shots": [ { "from": 0, "to": 3, "type": "wide", "move": "pushIn" } ]
}
```

Sets (set.kind) and their named spots -- places to put people and send them:
- podcastStudio { brand, options: { people: 1|2|3 } }: a recording room -- desk with microphones on arms, screens with waveforms, sound panels, the brand lit on the wall, an on-air light, shelf, plants. Spots: host, guest (guest2 with 3 people) -- seats at the desk --, center, door. Things: desk, sign, onAir, panels, shelf, plant, lamp, mic1, mic2, chair1, chair2.
- office { brand }: three desks with screens and laptops, a copier against the back wall, shelf, plants, window, clock. Spots: desk1, desk2, desk3 (seats), printer (standing at the copier), window, door, center. Things: printer, sign, shelf.
- cafe { brand }: counter with a coffee machine, three small tables with two chairs each, hanging lights. Spots: barista (behind the counter), order (in front of it), table1a, table1b, table2a, table2b, table3a, table3b (seats), door, center. Things: counter, coffee, sign, shelf.
- room { brand, options: { width, depth } }: an empty room to furnish with props. Spot: center.
- street { shops: [{ sign, side: 'left'|'right' }] }: the shopping street. Spots: start, startRight, and for each shop n: shopN, shopNDoor, shopNInside. Things: shopN.
A place is a spot's name or [x, z] in metres (the room's middle is [0, 0], its back wall is toward -z, the camera side +z).

actors: { id, at: spot | [x, z], yaw: degrees (optional; a spot already faces the right way), look: { shirt, pants, skin, hair, shoes, height }, headphones: colour }. Someone placed on a seat sits.

props (extra things): { id, kind, at | wall: 'back'|'left'|'right' with along (metres from that wall's left end) and height, yaw, text, options }. Kinds: table, desk, chair, stool, sofa, counter, shelf, plant, floorLamp, pendantLight, rug, monitor (options.content: 'waveform'|'chart'|'code'|'text'|exact words), laptop, microphone, mug, acousticPanels, wallSign (text: exact words), poster (text optional), onAirLight, clock, box, paperStack, printer, coffeeMachine, window.

actions -- { do, who, from, to, ... } in seconds; they blend in and out, several at once is fine:
- talk { at?: who they talk to } -- mouth and hands move. listen -- small nods, hands at rest. conversation { between: [ids], turn: seconds each } -- they take turns talking and look at each other (the easiest way to fill a dialogue).
- nod, laugh, wave. point { at }, look { at }, reach { at } -- at: a person, a thing, a spot or [x, z].
- type -- hands on the keyboard. sit / stand -- on the seat they are at or walk to.
- walk { dest: spot | [x, z], via: [places] } -- stands up first if seated; the walk takes from..to. After it they face the spot's way.
- pickUp { what } -- reaches for the thing (a printer hands over its paper) and carries it from then on.
- print { what: printer, sheets } -- the copier prints sheets into its tray from..to. open { what } -- opens something that opens.
Give everyone something to do the whole time someone sees them: a person with no action stands like a statue.

shots -- { from, to, type, of, over, move, side: 'left'|'right' }. They cover the video end to end with no gaps, and they are the storyboard's shots one for one.
- types: wide (the whole set), twoShot (the people together), medium (waist up), closeUp (a face), reaction (a face listening), overShoulder (of the speaker, over the listener's shoulder: over), insert (a close look at a thing: of a prop), follow (with someone who walks), orbit (circling them), high (from above), sign (the brand's sign: of 'sign').
- of: a person, a thing, or a list (the frame holds them all; leave it out for everyone).
- moves: pushIn (default), pullOut, truckLeft, truckRight, orbitLeft, orbitRight, rise, fall, static.
- The director finds an angle where nothing blocks the subject; you choose what the shot is of and why.

How an editor cuts it (the plan is checked against this before anything renders): a new shot at least every 3.5 s and none longer than 4.5 s (6 s for follow and orbit); never the same framing of the same subject twice in a row; everyone in the scene is on screen at least once. Start wide to show the place, go closer as it gets personal, cut to the listener's reaction, an insert on the thing that matters, and end on the brand. In 9:16 prefer medium, closeUp, overShoulder and reaction; wide shots read small.

Example -- the podcast (9:16, 10 s); it renders correctly in every theme:
```json
{
  "set": { "kind": "podcastStudio", "brand": "Soullens Studios" },
  "actors": [
    { "id": "ana", "at": "host", "look": { "shirt": "#2b6bff", "hair": "#3b2a20" } },
    { "id": "leo", "at": "guest", "look": { "shirt": "#ff6fb5", "hair": "#14121c", "skin": "#c98a5a" } }
  ],
  "actions": [
    { "do": "conversation", "between": ["ana", "leo"], "from": 0, "to": 8.2, "turn": 2.6 },
    { "do": "laugh", "who": "leo", "from": 8.2, "to": 9.4 },
    { "do": "laugh", "who": "ana", "from": 8.4, "to": 9.6 }
  ],
  "shots": [
    { "from": 0, "to": 2.6, "type": "wide", "move": "pushIn" },
    { "from": 2.6, "to": 4.6, "type": "closeUp", "of": "leo", "move": "pushIn", "side": "left" },
    { "from": 4.6, "to": 6.3, "type": "overShoulder", "of": "ana", "over": "leo", "move": "truckRight" },
    { "from": 6.3, "to": 8.2, "type": "reaction", "of": "ana", "move": "pushIn" },
    { "from": 8.2, "to": 10, "type": "sign", "of": "sign", "move": "pullOut" }
  ]
}
```

Example -- the copier (16:9, 10 s): someone types, sends a print, walks to the copier as it prints, takes the copies and walks out with them:
```json
{
  "set": { "kind": "office" },
  "actors": [ { "id": "sam", "at": "desk3", "look": { "shirt": "#00f0ff" } } ],
  "actions": [
    { "do": "type", "who": "sam", "from": 0, "to": 2.0 },
    { "do": "print", "what": "printer", "from": 1.2, "to": 4.6, "sheets": 6 },
    { "do": "walk", "who": "sam", "dest": "printer", "from": 2.2, "to": 5.0 },
    { "do": "pickUp", "who": "sam", "what": "printer", "from": 5.2 },
    { "do": "walk", "who": "sam", "dest": "door", "from": 6.4, "to": 9.6 }
  ],
  "shots": [
    { "from": 0, "to": 2.2, "type": "medium", "of": "sam", "move": "pushIn" },
    { "from": 2.2, "to": 4.2, "type": "insert", "of": "printer", "move": "pushIn" },
    { "from": 4.2, "to": 6.4, "type": "medium", "of": ["sam", "printer"], "move": "orbitRight" },
    { "from": 6.4, "to": 10, "type": "follow", "of": "sam", "side": "left", "move": "static" }
  ]
}
```
If the scene stops with "scene plan: ..." the message names what was wrong and the names that exist.
