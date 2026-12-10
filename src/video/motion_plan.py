"""Motion plans: a social video written as data -- the user's brand (name, colours, font, logo) and
the scenes that carry their message (a hook, a product, a list, a number, an offer, a quote, a
before and after, a call to action) -- instead of a page of code. The brand theme draws it
(src/motion/vendor/themes/brand.js); this module checks it the way an editor of short videos
would before anything renders: the first second grabs, every text can be read in the time it is
on screen, a voice fits its scene, the brand's colours can be read, and the video ends on what the
viewer should do."""

import base64
import io
import json
import math
import re
from typing import Any

KINDS = ("hook", "product", "list", "stat", "offer", "quote", "compare", "cta")
FONTS = ("sans", "serif", "mono")
LOOKS = ("bold", "soft", "clean")
TONES = ("dark", "light", "accent")
DEFAULT_TONE = {"hook": "accent", "product": "dark", "list": "dark", "stat": "accent", "offer": "accent", "quote": "light", "compare": "dark", "cta": "dark"}
REQUIRED = {
    "hook": ("text",), "product": ("image",), "list": ("items",), "stat": ("value", "label"),
    "offer": ("badge", "text"), "quote": ("text",), "compare": ("before", "after"), "cta": ("text",),
}

SLACK = 0.1
FIRST_KINDS = ("hook", "stat", "offer")
FIRST_LONGEST = 3.5
SHORTEST = 1.2
LONGEST = 6.0
LAST_SHORTEST = 1.8
READ_BASE = 0.7
READ_WORDS_PER_SECOND = 3.0
SPEAK_WORDS_PER_SECOND = 2.2
SPEAK_LEAD = 0.3
MAX_IMAGES = 4
PICTURE_BUDGET = 1_400_000  # characters of picture data in one page; a page may be 2 MiB
PICTURE_SIDE = 1280
SVG_LIMIT = 300_000
TEXT_CONTRAST = 4.5
ACCENT_CONTRAST = 3.0

RUBRIC = (
    "Look at the pictures as the viewer scrolling past would: does the first one stop the thumb? Can every "
    "word be read, is anything cut off or too close to the edge, are the brand's colours and name right, is "
    "the product picture sharp and not hidden, does the last one say what to do? If not, change the plan and "
    "draw again (up to three times)."
)

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_NUMBER = re.compile(r"^\D*?\d")


def _words(text: Any) -> int:
    return len(str(text).split())


def _rgb(color: str) -> tuple[int, int, int]:
    h = color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    n = int(h, 16)
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def _luminance(color: str) -> float:
    r, g, b = (((v / 255) / 12.92) if v / 255 <= 0.03928 else (((v / 255) + 0.055) / 1.055) ** 2.4 for v in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    x, y = _luminance(a), _luminance(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def _text_fields(scene: dict[str, Any]) -> list[tuple[str, Any, int]]:
    """Every piece of text the viewer reads in a scene: (name, text, most words)."""
    kind = scene.get("kind")
    out: list[tuple[str, Any, int]] = []

    def add(name: str, limit: int, source: dict[str, Any] | None = None) -> None:
        value = (source if source is not None else scene).get(name)
        if value not in (None, ""):
            out.append((name, value, limit))

    if kind == "hook":
        add("text", 8)
        add("sub", 14)
    elif kind == "product":
        add("title", 8)
        add("caption", 14)
        for n, callout in enumerate(scene.get("callouts") or [], start=1):
            if isinstance(callout, dict) and callout.get("text"):
                out.append((f"callout {n}", callout["text"], 4))
    elif kind == "list":
        add("title", 6)
        for n, item in enumerate(scene.get("items") or [], start=1):
            out.append((f"item {n}", item, 7))
    elif kind == "stat":
        add("label", 8)
    elif kind == "offer":
        add("text", 12)
        add("until", 10)
    elif kind == "quote":
        add("text", 24)
        add("by", 6)
    elif kind == "compare":
        for side in ("before", "after"):
            part = scene.get(side)
            if isinstance(part, dict):
                if part.get("label"):
                    out.append((f"{side} label", part["label"], 3))
                if part.get("text"):
                    out.append((f"{side} text", part["text"], 12))
    elif kind == "cta":
        add("text", 10)
        add("action", 5)
    return out


def image_paths(plan: Any) -> list[str]:
    """The pictures the plan names by project path (the logo and each product), in order."""
    if not isinstance(plan, dict):
        return []
    found: list[str] = []
    brand = plan.get("brand")
    sources = [brand.get("logo") if isinstance(brand, dict) else None]
    sources += [s.get("image") for s in plan.get("scenes") or [] if isinstance(s, dict)]
    for source in sources:
        if isinstance(source, str) and source and not source.startswith("data:") and source not in found:
            found.append(source)
    return found


def inline_picture(data: bytes, name: str) -> str:
    """A picture as a data address its page can draw, shrunk to the size a video needs."""
    from PIL import Image, ImageOps

    if name.lower().endswith(".svg"):
        if len(data) > SVG_LIMIT:
            raise ValueError("the SVG is too large")
        return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")
    try:
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    except (OSError, ValueError) as exc:
        raise ValueError("it is not a picture that can be read") from exc
    picture.thumbnail((PICTURE_SIDE, PICTURE_SIDE))
    out = io.BytesIO()
    if "A" in picture.getbands() or (picture.mode == "P" and "transparency" in picture.info):
        picture.convert("RGBA").save(out, "PNG", optimize=True)
        mime = "image/png"
    else:
        picture.convert("RGB").save(out, "JPEG", quality=82, optimize=True)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(out.getvalue()).decode("ascii")


def voice_lines(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """What the plan says aloud, scene by scene, ready for AddVoiceoverToVideo."""
    return [
        {"text": str(s["say"]), "start_seconds": round(float(s.get("from", 0)) + 0.2, 2)}
        for s in plan.get("scenes") or []
        if isinstance(s, dict) and s.get("say")
    ]


def problems(plan: Any, seconds: float, spans: list[tuple[float, float]] | None = None) -> str | None:
    """What is wrong with a plan, as one message to fix it by, or None. `spans` are the
    storyboard's shots: the plan's scenes must be the same ones, so the pictures and the video agree."""
    if not isinstance(plan, dict):
        return "plan must be an object: { brand, scenes }."
    found: list[str] = []

    brand = plan.get("brand")
    colors: dict[str, Any] = {}
    if not isinstance(brand, dict) or not str(brand.get("name") or "").strip():
        found.append("brand.name is missing: the brand's full name, as its brand pack writes it")
    else:
        given = brand.get("colors")
        colors = given if isinstance(given, dict) else {}
        for key in ("background", "text", "accent"):
            if not _HEX.match(str(colors.get(key, ""))):
                found.append(f"brand.colors.{key} must be a hex colour like '#0e1726'")
        if brand.get("font", "sans") not in FONTS:
            found.append(f"brand.font must be one of {', '.join(FONTS)}")
    if plan.get("look", "bold") not in LOOKS:
        found.append(f"look must be one of {', '.join(LOOKS)}")
    palette_ok = all(_HEX.match(str(colors.get(k, ""))) for k in ("background", "text", "accent"))

    scenes = [s for s in plan.get("scenes") or [] if isinstance(s, dict)]
    if not scenes:
        found.append("there are no scenes: give scenes [{ from, to, kind, ... }]")
    if palette_ok and scenes:
        if contrast(colors["text"], colors["background"]) < TEXT_CONTRAST:
            found.append(
                f"brand.colors.text {colors['text']} on background {colors['background']} cannot be read "
                f"(contrast {contrast(colors['text'], colors['background']):.1f}, needs {TEXT_CONTRAST:g}): use the brand's "
                "lightest and darkest colours for these two"
            )
        tones = {s.get("tone") or DEFAULT_TONE.get(str(s.get("kind"))) for s in scenes}
        if "accent" in tones:
            best = max(contrast(colors["text"], colors["accent"]), contrast(colors["background"], colors["accent"]))
            if best < ACCENT_CONTRAST:
                found.append(
                    f"text cannot be read on the accent colour {colors['accent']} (best contrast {best:.1f}, needs "
                    f"{ACCENT_CONTRAST:g}): give those scenes tone 'dark' or 'light', or choose a stronger accent"
                )

    pictures = 0
    expected = 0.0
    previous = None
    for n, s in enumerate(scenes, start=1):
        kind = str(s.get("kind"))
        if kind not in KINDS:
            found.append(f"scene {n}: kind must be one of {', '.join(KINDS)}")
            continue
        if s.get("tone") is not None and s.get("tone") not in TONES:
            found.append(f"scene {n} ({kind}): tone must be one of {', '.join(TONES)}")
        for field in REQUIRED[kind]:
            if s.get(field) in (None, "", []):
                found.append(f"scene {n} ({kind}): {field} is missing")
        start, end = float(s.get("from", -1)), float(s.get("to", -1))
        length = end - start
        if abs(start - expected) > SLACK:
            found.append(f"scene {n} starts at {start:g} s but should start at {expected:g} s, where the scene before ends")
        expected = end
        longest = FIRST_LONGEST if n == 1 else LONGEST
        if length > longest + SLACK:
            found.append(f"scene {n} ({kind}) lasts {length:g} s: at most {longest:g} s, then the picture must change")
        if length < SHORTEST - SLACK:
            found.append(f"scene {n} ({kind}) lasts {length:g} s: at least {SHORTEST:g} s or nobody sees it")
        if n == 1 and kind not in FIRST_KINDS:
            found.append(f"scene 1 is a {kind}: open with a hook, a stat or an offer -- what makes someone stop scrolling")
        if previous == kind:
            found.append(f"scene {n} is a {kind} like the scene before: change the kind")
        previous = kind

        if kind == "product":
            pictures += 1
            for c, callout in enumerate(s.get("callouts") or [], start=1):
                at = callout.get("at") if isinstance(callout, dict) else None
                if not (isinstance(at, list) and len(at) == 2 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in at)):
                    found.append(f"scene {n} callout {c}: at is [x, y] on the picture, each from 0 to 1")
            if len(s.get("callouts") or []) > 3:
                found.append(f"scene {n} (product): at most 3 callouts")
        if kind == "list" and not 2 <= len(s.get("items") or []) <= 5:
            found.append(f"scene {n} (list): 2 to 5 items")
        if kind == "stat" and len(str(s.get("value", ""))) > 10:
            found.append(f"scene {n} (stat): value is the number itself ('3x', '98%', '$12'), at most 10 characters")
        if kind == "stat" and s.get("value") and not _NUMBER.match(str(s["value"])):
            found.append(f"scene {n} (stat): value '{s['value']}' has no number in it")
        if kind == "offer" and len(str(s.get("badge", ""))) > 12:
            found.append(f"scene {n} (offer): badge is the short hook ('-30%', '2x1'), at most 12 characters")
        if kind == "compare":
            for side in ("before", "after"):
                if not (isinstance(s.get(side), dict) and s[side].get("text")):
                    found.append(f"scene {n} (compare): {side} needs text")

        words = 0
        for name, text, limit in _text_fields(s):
            count = _words(text)
            words += count
            if count > limit:
                found.append(f"scene {n} ({kind}) {name} has {count} words: at most {limit}, say it shorter")
        if kind == "stat":
            words += 1
        needed = READ_BASE + words / READ_WORDS_PER_SECOND
        if words and length + SLACK < needed:
            found.append(f"scene {n} ({kind}) shows {words} words for {length:g} s: it needs {needed:.1f} s to be read, give it more time or fewer words")
        if s.get("say"):
            said = _words(s["say"])
            room = max(0.0, length - SPEAK_LEAD) * SPEAK_WORDS_PER_SECOND
            if said > room + 0.5:
                found.append(f"scene {n} ({kind}) says {said} words in {length:g} s: it fits about {math.floor(room + 0.5)}, shorten what is said")

    if pictures > MAX_IMAGES:
        found.append(f"{pictures} product scenes: at most {MAX_IMAGES} pictures")
    if scenes and abs(expected - seconds) > SLACK:
        found.append(f"the scenes end at {expected:g} s but the video is {seconds:g} s")
    if scenes and str(scenes[-1].get("kind")) != "cta":
        found.append("the last scene must be a cta: end on what the viewer should do, with the brand")
    if scenes and str(scenes[-1].get("kind")) == "cta" and float(scenes[-1].get("to", 0)) - float(scenes[-1].get("from", 0)) < LAST_SHORTEST - SLACK:
        found.append(f"the cta must stay at least {LAST_SHORTEST:g} s so it can be read and remembered")
    if len([s for s in scenes if s.get("say")]) > 12:
        found.append("at most 12 scenes can have a voice line")
    if spans is not None and scenes:
        mine = [(float(s.get("from", 0)), float(s.get("to", 0))) for s in scenes]
        if len(mine) != len(spans) or any(abs(a - c) > SLACK or abs(b - d) > SLACK for (a, b), (c, d) in zip(mine, spans)):
            listing = ", ".join(f"{a:g}-{b:g}" for a, b in spans)
            found.append(f"the plan's scenes must be the storyboard's shots, one for one ({listing} s)")
    if not found:
        return None
    return "the motion plan needs fixing: " + "; ".join(found[:12]) + ". Fix the plan and call again."


def page(plan: dict[str, Any], seconds: float, pictures: dict[str, str] | None = None) -> str:
    """The page that plays a plan in the brand theme. `pictures` maps each project path the plan
    names to the picture itself as a data address: the page has no network."""
    pictures = pictures or {}
    ready = json.loads(json.dumps(plan))
    brand = ready.get("brand")
    if isinstance(brand, dict) and brand.get("logo") in pictures:
        brand["logo"] = pictures[brand["logo"]]
    for scene in ready.get("scenes") or []:
        if isinstance(scene, dict) and scene.get("image") in pictures:
            scene["image"] = pictures[scene["image"]]
    data = json.dumps({**ready, "seconds": seconds}, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><script type="module">'
        f"import {{ play }} from 'theme'; play({data});"
        "</script></body></html>"
    )
