"""Motion plans: a social video written as data -- the brand and its scenes -- checked like an editor
of short videos would before it renders, played by the brand theme, with the user's pictures
brought into the page."""

import copy
import io
import json
import re

import pytest
from PIL import Image

from src.motion import config as motion_config
from src.motion.page import library
from src.video import motion_plan, overlay, themes
from tests.unit.video.test_video_scene import FakeFiles, FakeMotion, board, tools

EXAMPLES = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (themes.FOLDER / "examples").glob("*.json")}
BRAND_EXAMPLES = {name: example for name, example in EXAMPLES.items() if example.get("theme") == "brand"}


def small():
    return {
        "brand": {"name": "Kettle & Co", "colors": {"background": "#1b1410", "text": "#f6ede0", "accent": "#e0903c"}},
        "scenes": [
            {"from": 0, "to": 3, "kind": "hook", "text": "Better coffee for your morning"},
            {"from": 3, "to": 7.4, "kind": "list", "title": "Why it's different", "items": ["Roasted to order", "Direct from farmers"]},
            {"from": 7.4, "to": 10, "kind": "cta", "text": "Order today", "action": "Link in bio"},
        ],
    }


def png(width=40, height=30, mode="RGB"):
    out = io.BytesIO()
    Image.new(mode, (width, height), "white").save(out, "PNG")
    return out.getvalue()


def test_the_brand_scenes_are_all_good_plans():
    assert {"kettle", "launch", "coach"} <= set(BRAND_EXAMPLES)
    for name, example in BRAND_EXAMPLES.items():
        assert example["aspect_ratio"] in ("16:9", "9:16", "1:1"), name
        assert motion_plan.problems(example["plan"], example["seconds"]) is None, name


def test_the_examples_in_the_brand_guide_are_good_plans_too():
    guide = themes.guide("brand")
    plans = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", guide, flags=re.DOTALL)]
    full = [p for p in plans if len(p.get("scenes", [])) > 2]
    assert len(full) >= 2 and guide.count("Brief:") >= 2
    tested = [example["plan"] for example in BRAND_EXAMPLES.values()]
    for plan in full:
        assert plan not in tested
        assert motion_plan.problems(plan, plan["scenes"][-1]["to"]) is None


def test_the_brand_guide_stands_alone():
    guide = themes.guide("brand")

    assert guide.startswith('THEME brand ("Redes sociales")')
    assert "Three.js" not in guide.split("Two briefs")[0]


def test_the_brand_theme_is_served_to_the_motion_service():
    assert "brand" in motion_config.THEMES and "brand" in themes.KEYS
    assert library(f"{motion_config.THEME_BASE}brand.js") is not None


def test_a_small_plan_passes():
    assert motion_plan.problems(small(), 10) is None


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda p: p["scenes"][1].__setitem__("from", 3.6), "should start at 3 s"),
        (lambda p: p["scenes"].pop(), "the scenes end at 7.4 s but the video is 10 s"),
        (lambda p: p["scenes"][-1].update(kind="quote", text="Hello"), "last scene must be a cta"),
        (lambda p: p["scenes"][0].update(text="one two three four five six seven eight nine"), "at most 8"),
        (lambda p: p["scenes"][0].update(kind="list", items=["a", "b"]), "open with a hook"),
        (lambda p: p["scenes"][0].update(to=1.5) or p["scenes"][1].update({"from": 1.5}), "to be read"),
        (lambda p: p["scenes"][0].update(say="one two three four five six seven eight nine ten eleven"), "shorten what is said"),
        (lambda p: p["scenes"][1].update(kind="hook", text="Again"), "like the scene before") if False else (lambda p: p["scenes"].insert(1, {**p["scenes"][0], "from": 3, "to": 4}), "like the scene before"),
        (lambda p: p["scenes"][0].update(kind="slideshow"), "kind must be one of"),
        (lambda p: p["scenes"][0].update(to=5), "lasts 5 s"),
        (lambda p: p["scenes"][1].update(items=["only one"]), "2 to 5 items"),
        (lambda p: p["scenes"][-1].update(**{"from": 9.2}) or p["scenes"][1].update(to=9.2), "cta must stay"),
        (lambda p: p["brand"].pop("name"), "brand.name is missing"),
        (lambda p: p["brand"]["colors"].update(accent="orange"), "brand.colors.accent must be a hex"),
        (lambda p: p["brand"]["colors"].update(text="#2a2018"), "cannot be read"),
        (lambda p: p["brand"].update(font="comic"), "brand.font must be"),
        (lambda p: p.update(look="neon"), "look must be"),
        (lambda p: p["scenes"][0].update(tone="purple"), "tone must be"),
    ],
)
def test_the_editor_names_what_to_fix(change, said):
    plan = small()
    change(plan)

    found = motion_plan.problems(plan, 10)

    assert found and said in found and found.startswith("the motion plan needs fixing")


def test_text_must_be_readable_on_the_accent_colour():
    plan = small()
    plan["brand"]["colors"] = {"background": "#767676", "text": "#ffffff", "accent": "#ababab"}

    assert "on the accent colour" in motion_plan.problems(plan, 10)
    plan["scenes"][0]["tone"] = "dark"
    assert motion_plan.problems(plan, 10) is None


def test_a_stat_needs_a_number_and_an_offer_a_short_badge():
    plan = small()
    plan["scenes"][1] = {"from": 3, "to": 7.4, "kind": "stat", "value": "many", "label": "happy people"}
    assert "has no number" in motion_plan.problems(plan, 10)

    plan["scenes"][1] = {"from": 3, "to": 7.4, "kind": "offer", "badge": "a very long badge", "text": "First bag"}
    assert "badge is the short hook" in motion_plan.problems(plan, 10)


def test_callouts_point_at_the_picture():
    plan = small()
    plan["scenes"][1] = {"from": 3, "to": 7.4, "kind": "product", "image": "bag.png", "callouts": [{"text": "Fresh", "at": [1.4, 0.2]}]}

    assert "each from 0 to 1" in motion_plan.problems(plan, 10)
    plan["scenes"][1]["callouts"][0]["at"] = [0.4, 0.2]
    assert motion_plan.problems(plan, 10) is None
    del plan["scenes"][1]["image"]
    assert "image is missing" in motion_plan.problems(plan, 10)


def test_the_plans_scenes_are_the_storyboards_shots():
    plan = small()
    spans = [(0, 3), (3, 7.4), (7.4, 10)]

    assert motion_plan.problems(plan, 10, spans) is None
    assert "one for one" in motion_plan.problems(plan, 10, [(0, 5), (5, 10)])


def test_a_page_plays_the_plan_with_its_pictures():
    plan = small()
    plan["brand"]["logo"] = "logo.svg"
    plan["scenes"][1] = {"from": 3, "to": 7.4, "kind": "product", "image": "bag.png", "title": "A </script> B"}

    page = motion_plan.page(plan, 10, {"bag.png": "data:image/png;base64,AAA", "logo.svg": "data:image/svg+xml;base64,BBB"})

    assert "import { play } from 'theme'" in page and '"seconds": 10' in page
    assert "data:image/png;base64,AAA" in page and "data:image/svg+xml;base64,BBB" in page and "bag.png" not in page
    assert "</script> B" not in page
    assert plan["scenes"][1]["image"] == "bag.png"


def test_the_pictures_a_plan_names_are_found_once():
    plan = small()
    plan["brand"]["logo"] = "logo.svg"
    plan["scenes"][0].update(image="bag.png")
    plan["scenes"][1].update(image="bag.png")
    plan["scenes"][2].update(image="data:image/png;base64,AAA")

    assert motion_plan.image_paths(plan) == ["logo.svg", "bag.png"]
    assert motion_plan.image_paths("nothing") == []


def test_what_the_plan_says_becomes_the_voiceover_lines():
    plan = small()
    plan["scenes"][0]["say"] = "Better coffee."
    plan["scenes"][2]["say"] = "Order today."

    assert motion_plan.voice_lines(plan) == [
        {"text": "Better coffee.", "start_seconds": 0.2},
        {"text": "Order today.", "start_seconds": 7.6},
    ]


def test_a_picture_is_shrunk_to_a_size_a_video_needs():
    big = motion_plan.inline_picture(png(3000, 2000), "photo.png")
    drawn = Image.open(io.BytesIO(__import__("base64").b64decode(big.split(",", 1)[1])))

    assert big.startswith("data:image/jpeg;base64,") and max(drawn.size) == motion_plan.PICTURE_SIDE
    assert motion_plan.inline_picture(png(mode="RGBA"), "logo.png").startswith("data:image/png;base64,")
    assert motion_plan.inline_picture(b"<svg/>", "logo.SVG").startswith("data:image/svg+xml;base64,")
    with pytest.raises(ValueError, match="too large"):
        motion_plan.inline_picture(b"x" * (motion_plan.SVG_LIMIT + 1), "logo.svg")
    with pytest.raises(ValueError, match="not a picture"):
        motion_plan.inline_picture(b"not a picture", "photo.png")


def shots(plan):
    return [{"start_seconds": s["from"], "end_seconds": s["to"], "shows": "x", "camera": "y"} for s in plan["scenes"]]


def with_product():
    plan = copy.deepcopy(small())
    plan["scenes"][0]["say"] = "Better coffee for your morning."
    plan["scenes"][1] = {"from": 3, "to": 7.4, "kind": "product", "image": "bag.png", "title": "Great beans"}
    return plan


def call(plan, **more):
    return {
        "project": "Campana", "output_path": "post", "summary": "A coffee post", "plan": plan, "seconds": 10,
        "aspect_ratio": "9:16", "theme": "brand", "storyboard_path": "storyboard.json", **more,
    }


@pytest.fixture
def frames(monkeypatch):
    async def sheet(data, **_):
        return b"\x89PNG", overlay.VideoInfo(540, 960, 10.0, False)

    monkeypatch.setattr(overlay, "frame_sheet", sheet)


async def test_render_code_video_plays_a_motion_plan_with_its_pictures(frames):
    plan = with_product()
    stored = {
        "Campana/storyboard.json": board(seconds=10, aspect_ratio="9:16", theme="brand", shots=shots(plan)),
        "Campana/bag.png": png(2400, 1600),
    }
    motion = FakeMotion()
    tool = tools(FakeFiles(stored=stored), motion)["RenderCodeVideo"]

    assert await tool.check(**call(plan)) is None
    reply = await tool.handler(**call(plan))

    request = motion.requests[0]
    assert request.theme == "brand" and "play(" in request.html
    assert "data:image/jpeg;base64," in request.html and "bag.png" not in request.html
    text = reply.text if hasattr(reply, "text") else reply
    assert "AddVoiceoverToVideo" in text and "Better coffee for your morning." in text


async def test_a_picture_the_plan_names_must_exist(frames):
    plan = with_product()
    stored = {"Campana/storyboard.json": board(seconds=10, aspect_ratio="9:16", theme="brand", shots=shots(plan))}
    motion = FakeMotion()
    tool = tools(FakeFiles(stored=stored), motion)["RenderCodeVideo"]

    said = await tool.handler(**call(plan))

    assert "'bag.png' cannot be read" in said and motion.requests == []


async def test_a_motion_plan_the_editor_refuses_is_not_rendered(frames):
    plan = with_product()
    plan["scenes"][-1]["kind"] = "hook"
    stored = {
        "Campana/storyboard.json": board(seconds=10, aspect_ratio="9:16", theme="brand", shots=shots(plan)),
        "Campana/bag.png": png(),
    }
    motion = FakeMotion()
    tool = tools(FakeFiles(stored=stored), motion)["RenderCodeVideo"]

    said = await tool.handler(**call(plan))

    assert "the motion plan needs fixing" in said and motion.requests == []


async def test_a_storyboard_is_drawn_from_a_motion_plan(frames, monkeypatch):
    plan = with_product()
    stored = {"Campana/bag.png": png()}
    motion = FakeMotion()
    draw = tools(FakeFiles(stored=stored), motion)["DrawStoryboard"]

    async def stills(*_a, **_k):
        return b"sheet"

    monkeypatch.setattr("src.video.tools._scene_pictures", stills)
    said = await draw.handler(
        project="Campana", kind="code", aspect_ratio="9:16", theme="brand", plan=plan, path="post-storyboard.jpg",
        shots=[{"start_seconds": a["from"], "end_seconds": a["to"]} for a in plan["scenes"]],
    )

    text = said.text if hasattr(said, "text") else said
    assert "Saved Campana/post-storyboard.jpg" in text and "stop the thumb" in text


async def test_a_redrawn_storyboard_says_when_nothing_changed(frames, monkeypatch):
    plan = with_product()
    draw = tools(FakeFiles(stored={"Campana/bag.png": png()}), FakeMotion())["DrawStoryboard"]
    sheets = [b"one", b"one", b"two"]

    async def stills(*_a, **_k):
        return sheets.pop(0)

    monkeypatch.setattr("src.video.tools._scene_pictures", stills)
    args = {
        "project": "Campana", "kind": "code", "aspect_ratio": "9:16", "theme": "brand", "plan": plan, "path": "post-storyboard.jpg",
        "shots": [{"start_seconds": a["from"], "end_seconds": a["to"]} for a in plan["scenes"]],
    }
    texts = []
    for _ in range(3):
        said = await draw.handler(**args)
        texts.append(said.text if hasattr(said, "text") else said)

    assert "IDENTICAL TO THE PREVIOUS" not in texts[0]
    assert "IDENTICAL TO THE PREVIOUS" in texts[1]
    assert "IDENTICAL TO THE PREVIOUS" not in texts[2]
