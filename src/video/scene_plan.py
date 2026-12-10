"""Scene plans: a code video written as data -- the set, the people and what they do, the things
in the room and the shots -- instead of a page of Three.js. The theme's play() builds it from
tested pieces and directs the camera (src/motion/vendor/themes/plan.js); this module turns a plan
into that page and, before anything renders, critiques it the way an editor would: shots that
cover the video end to end, short enough and different enough to cut together, everyone in the
picture doing something, and names that exist."""

import json
import math
import re
from typing import Any

# The names plan.js knows. Kept here so a plan is corrected before a render is spent on it; the
# page checks them again and its error names the right ones.
SETS: dict[str, dict[str, tuple[str, ...]]] = {
    "podcastStudio": {
        "spots": ("host", "guest", "guest2", "center", "door", "sign"),
        "props": ("desk", "chair1", "chair2", "chair3", "mic1", "mic2", "mic3", "panels", "sign", "onAir", "shelf", "plant", "lamp", "door"),
    },
    "office": {
        "spots": ("desk1", "desk2", "desk3", "printer", "door", "window", "center"),
        "props": ("printer", "sign", "shelf", "door"),
    },
    "cafe": {
        "spots": ("barista", "order", "table1a", "table1b", "table2a", "table2b", "table3a", "table3b", "door", "center"),
        "props": ("counter", "coffee", "sign", "shelf", "door"),
    },
    "shop": {
        "spots": ("clerk", "customer", "browse", "door", "center"),
        "props": ("counter", "register", "shelf", "display", "sign", "door"),
    },
    "reception": {
        "spots": ("reception", "visitor", "wait1", "wait2", "door", "center"),
        "props": ("desk", "forms", "sofa", "table", "shelf", "sign", "door"),
    },
    "room": {"spots": ("center", "back", "front", "left", "right", "door"), "props": ("sign", "door")},
    "street": {"spots": ("start", "startRight"), "props": ()},
}
PROP_KINDS = (
    "table", "desk", "chair", "stool", "sofa", "counter", "shelf", "plant", "floorLamp", "pendantLight", "rug",
    "monitor", "laptop", "microphone", "mug", "acousticPanels", "wallSign", "poster", "onAirLight", "clock", "box",
    "paperStack", "printer", "coffeeMachine", "door", "window",
)
ACTIONS = (
    "sit", "stand", "walk", "talk", "listen", "conversation", "nod", "laugh", "wave", "point", "look", "type",
    "reach", "pickUp", "carry", "print", "open", "give",
)
SHOT_TYPES = ("wide", "medium", "closeUp", "reaction", "overShoulder", "twoShot", "insert", "follow", "orbit", "high", "sign")
MOVES = ("pushIn", "pullOut", "truckLeft", "truckRight", "orbitLeft", "orbitRight", "rise", "fall", "static")

# the editor's rules
SECONDS_PER_SHOT = 3.5  # at least one cut this often
LONGEST_SHOT = 4.5
LONGEST_MOVING_SHOT = 6.0  # a follow or an orbit may run longer: the camera is travelling
MOVING = ("follow", "orbit")
SLACK = 0.1

RUBRIC = (
    "Look at the pictures as an editor: does every shot show what its line in the storyboard says, from a "
    "different framing than the shot before (wide, then closer, then a reaction...)? Is someone moving -- "
    "talking with their hands, walking, reaching -- in most shots? Are the faces and the words big enough to "
    "read in this shape? Is anything blocking the subject? If not, change the plan and draw again (up to three "
    "times)."
)


def _ids(value: Any) -> list[str]:
    if value is None:
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _spot_names(kind: str, plan: dict[str, Any]) -> set[str]:
    names = set(SETS.get(kind, {}).get("spots", ()))
    if kind == "street":
        for n in range(1, len((plan.get("set") or {}).get("shops") or []) + 1):
            names |= {f"shop{n}", f"shop{n}Door", f"shop{n}Inside"}
    return names


def _thing_names(kind: str, plan: dict[str, Any]) -> set[str]:
    names = set(SETS.get(kind, {}).get("props", ()))
    if kind == "street":
        names |= {f"shop{n}" for n in range(1, len((plan.get("set") or {}).get("shops") or []) + 1)}
    return names | {str(p.get("id")) for p in plan.get("props") or [] if isinstance(p, dict)}


SIGN_KEYS = ("background", "color", "border")
MATERIALS = ("wall", "floor", "wood", "cloth", "metal", "trim", "leaves", "goods")
_HEX6 = re.compile(r"#[0-9a-fA-F]{6}")


def _paint_problems(label: str, colors: Any) -> list[str]:
    if not isinstance(colors, dict) or not colors:
        return [f"{label} must be {{ material: '#hex' }} with materials from {', '.join(MATERIALS)}"]
    found = [f"{label}: '{name}' is not a material (use {', '.join(MATERIALS)})" for name in colors if name not in MATERIALS]
    found += [f"{label}.{name} must be a hex colour like '#ff8a00'" for name, value in colors.items() if name in MATERIALS and not (isinstance(value, str) and _HEX6.fullmatch(value))]
    return found


def _sign_problems(look: Any) -> list[str]:
    if not isinstance(look, dict) or not look:
        return ["set.sign must be { background, color, border } with hex colours like '#ff8a00'"]
    found = [f"set.sign.{key} is not a setting (use {', '.join(SIGN_KEYS)})" for key in look if key not in SIGN_KEYS]
    found += [
        f"set.sign.{key} must be a hex colour like '#ff8a00'"
        for key, value in look.items()
        if key in SIGN_KEYS and not (isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value))
    ]
    return found


def problems(plan: Any, seconds: float, spans: list[tuple[float, float]] | None = None) -> str | None:
    """What is wrong with a plan, as one message to fix it by, or None. `spans` are the
    storyboard's shots: the plan's shots must be the same ones, so the pictures and the video agree."""
    if not isinstance(plan, dict):
        return "plan must be an object: { set, actors, props, actions, shots }."
    found: list[str] = []
    set_spec = plan.get("set") or {}
    kind = str(set_spec.get("kind", "room")) if isinstance(set_spec, dict) else ""
    if kind not in SETS:
        found.append(f"set.kind '{kind}' does not exist (sets: {', '.join(SETS)})")
    if isinstance(set_spec, dict) and (look := set_spec.get("sign")) is not None:
        found.extend(_sign_problems(look))
    if isinstance(set_spec, dict) and (colors := set_spec.get("paint")) is not None:
        found.extend(_paint_problems("set.paint", colors))
    for n, item in enumerate(plan.get("paints") or [], start=1):
        if not isinstance(item, dict) or not item.get("of"):
            found.append(f"paints {n}: say which thing with of, and the colours: {{ of, wood: '#hex' }}")
        else:
            found.extend(_paint_problems(f"paints {n} ('{item['of']}')", {k: v for k, v in item.items() if k != "of"}))
    for item in plan.get("props") or []:
        if isinstance(item, dict) and item.get("paint") is not None:
            found.extend(_paint_problems(f"prop '{item.get('id')}'.paint", item["paint"]))
    spots = _spot_names(kind, plan)
    things = _thing_names(kind, plan)
    actors = [a for a in plan.get("actors") or [] if isinstance(a, dict)]
    people = [str(a.get("id")) for a in actors]
    if len(set(people)) != len(people) or any(p in ("None", "") for p in people):
        found.append("every actor needs its own id")
    named = set(people) | things

    def place_ok(place: Any, label: str) -> None:
        if isinstance(place, str):
            if place not in spots and place not in things:
                found.append(f"{label}: no spot '{place}' in a {kind} (spots: {', '.join(sorted(spots))}; "
                             f"things to walk to or sit at: {', '.join(sorted(things)) or 'none'}; or give [x, z])")
        elif not (isinstance(place, list) and len(place) in (2, 3) and all(isinstance(v, (int, float)) for v in place)):
            found.append(f"{label}: a place is a spot's name or [x, z]")

    for a in actors:
        if "at" in a:
            place_ok(a["at"], f"actor '{a.get('id')}'")
    for p in plan.get("props") or []:
        if not isinstance(p, dict) or p.get("kind") not in PROP_KINDS:
            found.append(f"prop '{p.get('id') if isinstance(p, dict) else p}': kind must be one of {', '.join(PROP_KINDS)}")
        elif not p.get("wall") and "at" in p:
            place_ok(p["at"], f"prop '{p.get('id')}'")

    busy: set[str] = set()
    for n, a in enumerate(plan.get("actions") or [], start=1):
        if not isinstance(a, dict) or a.get("do") not in ACTIONS:
            found.append(f"action {n}: 'do' must be one of {', '.join(ACTIONS)}")
            continue
        what = a["do"]
        who = _ids(a.get("between")) if what == "conversation" else _ids(a.get("who"))
        for w in who:
            if w not in people:
                found.append(f"action {n} ({what}): no person '{w}' (people: {', '.join(people) or 'none'})")
        busy |= set(who)
        start, end = float(a.get("from", 0)), float(a.get("to", seconds))
        if start < -SLACK or end > seconds + SLACK or end < start:
            found.append(f"action {n} ({what}) runs {start:g}-{end:g} s, outside the video's 0-{seconds:g} s")
        if what in ("print", "open", "pickUp") and str(a.get("what")) not in things:
            found.append(f"action {n} ({what}): no thing '{a.get('what')}' (things: {', '.join(sorted(things)) or 'none'})")
        if what in ("point", "look", "reach") and a.get("at") is None:
            found.append(f"action {n} ({what}): say at what (a person, a thing, a spot or [x, z])")
        if what == "give":
            if str(a.get("at")) not in people:
                found.append(f"action {n} (give): say who gets it with at (people: {', '.join(people) or 'none'})")
            busy.add(str(a.get("at")))
            if a.get("what") is not None and str(a.get("what")) not in things:
                found.append(f"action {n} (give): no thing '{a.get('what')}' (things: {', '.join(sorted(things)) or 'none'})")
        if what == "walk":
            if a.get("dest") is None:
                found.append(f"action {n} (walk): say where to with dest")
            else:
                place_ok(a["dest"], f"action {n} (walk)")
    idle = [p for p in people if p not in busy]
    if idle:
        found.append(f"{', '.join(idle)} {'does' if len(idle) == 1 else 'do'} nothing: give everyone in the scene "
                     "something to do (talk, listen, type, walk...) or they stand like statues")

    shots = [s for s in plan.get("shots") or [] if isinstance(s, dict)]
    if not shots:
        found.append("there are no shots: give shots [{ from, to, type, of, move }]")
    seen: set[str] = set()
    previous: tuple[str, tuple[str, ...]] | None = None
    expected = 0.0
    for n, s in enumerate(shots, start=1):
        start, end = float(s.get("from", -1)), float(s.get("to", -1))
        shot_type = str(s.get("type"))
        if shot_type not in SHOT_TYPES:
            found.append(f"shot {n}: type must be one of {', '.join(SHOT_TYPES)}")
        if s.get("move") is not None and s.get("move") not in MOVES:
            found.append(f"shot {n}: move must be one of {', '.join(MOVES)}")
        if abs(start - expected) > SLACK:
            found.append(f"shot {n} starts at {start:g} s but should start at {expected:g} s, where the shot before ends")
        expected = end
        longest = LONGEST_MOVING_SHOT if shot_type in MOVING else LONGEST_SHOT
        if end - start > longest + SLACK:
            found.append(f"shot {n} lasts {end - start:g} s: cut within {longest:g} s to a new framing")
        subjects = _ids(s.get("of")) or people
        for ref in [*subjects, *_ids(s.get("over"))]:
            if ref not in named:
                found.append(f"shot {n}: nothing called '{ref}' (people: {', '.join(people) or 'none'}; things: {', '.join(sorted(things)) or 'none'})")
        if shot_type == "overShoulder" and not s.get("over"):
            found.append(f"shot {n} (overShoulder): say whose shoulder with over")
        if shot_type == "sign" and not (set_spec.get("brand") if isinstance(set_spec, dict) else None) and not _ids(s.get("of")):
            found.append(f"shot {n} (sign): the set has no brand -- give set.brand or say which sign with of")
        now = (shot_type, tuple(subjects))
        if previous == now:
            found.append(f"shot {n} repeats shot {n - 1} ({shot_type} of {', '.join(subjects)}): change the framing or the subject")
        previous = now
        seen |= set(subjects) | set(_ids(s.get("over")))
    if shots and abs(expected - seconds) > SLACK:
        found.append(f"the shots end at {expected:g} s but the video is {seconds:g} s")
    if shots and len(shots) < math.ceil(seconds / SECONDS_PER_SHOT):
        found.append(f"{len(shots)} shots for {seconds:g} s is too static: cut at least every {SECONDS_PER_SHOT:g} s "
                     f"({math.ceil(seconds / SECONDS_PER_SHOT)} shots or more)")
    if len(shots) > 2 and len({str(s.get('type')) for s in shots}) < 2:
        found.append("every shot is the same kind: mix wide, medium, close-ups, reactions, inserts")
    unseen = [p for p in people if p not in seen]
    if unseen:
        found.append(f"{', '.join(unseen)} {'is' if len(unseen) == 1 else 'are'} never on screen: give them a shot")
    if spans is not None and shots:
        mine = [(float(s.get("from", 0)), float(s.get("to", 0))) for s in shots]
        if len(mine) != len(spans) or any(abs(a - c) > SLACK or abs(b - d) > SLACK for (a, b), (c, d) in zip(mine, spans)):
            listing = ", ".join(f"{a:g}-{b:g}" for a, b in spans)
            found.append(f"the plan's shots must be the storyboard's shots, one for one ({listing} s)")
    if not found:
        return None
    return "the scene plan needs fixing: " + "; ".join(found[:12]) + ". Fix the plan and call again."


def page(plan: dict[str, Any], seconds: float) -> str:
    """The scene page that plays a plan in the theme."""
    data = json.dumps({**plan, "seconds": seconds}, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><script type="module">'
        f"import {{ play }} from 'theme'; play({data});"
        "</script></body></html>"
    )
