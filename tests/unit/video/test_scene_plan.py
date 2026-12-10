"""Scene plans: a code video written as data, critiqued like an editor would before it renders,
and played by the theme; the standard scenes (the test set) are all good plans, and every theme
can play them."""

import copy
import json
import re

import pytest

from src.motion import config as motion_config
from src.motion.page import library
from src.video import scene_plan, themes
from src.video.tool_schemas import DrawStoryboard, RenderCodeVideo
from tests.unit.video.test_video_scene import FakeFiles, FakeMotion, board, tools

EXAMPLES = {
    path.stem: example
    for path in (themes.FOLDER / "examples").glob("*.json")
    if (example := json.loads(path.read_text(encoding="utf-8"))).get("theme") != "brand"
}


def podcast():
    return copy.deepcopy(EXAMPLES["podcast"]["plan"])


def spans(plan):
    return [(s["from"], s["to"]) for s in plan["shots"]]


def test_the_standard_scenes_are_all_good_plans():
    assert {"podcast", "printer", "cafe", "street", "shop", "reception", "studio"} <= set(EXAMPLES)
    for name, example in EXAMPLES.items():
        assert example["aspect_ratio"] in ("16:9", "9:16", "1:1"), name
        assert scene_plan.problems(example["plan"], example["seconds"]) is None, name


def test_the_examples_in_the_guide_are_good_plans_too():
    guide = themes.guide("blocks")
    blocks = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", guide, flags=re.DOTALL)]
    full = [b for b in blocks if len(b.get("shots", [])) > 1]
    assert len(full) >= 2
    for plan in full:
        assert scene_plan.problems(plan, 10) is None


def test_the_guide_teaches_with_briefs_that_are_not_the_test_scenes():
    guide = themes.guide("blocks")
    taught = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", guide, flags=re.DOTALL)]
    tested = [example["plan"] for example in EXAMPLES.values()]
    assert guide.count("Brief:") >= 2
    for plan in taught:
        assert plan not in tested
    assert "never one of the examples" in guide


def test_a_thing_is_a_place_to_walk_to_or_sit_at():
    plan = {
        "set": {"kind": "room"},
        "props": [{"id": "bench", "kind": "table", "at": [0, 0, -1]}, {"id": "seat", "kind": "chair", "at": [1, 0, 0]}],
        "actors": [{"id": "lu", "at": "seat"}],
        "actions": [{"do": "walk", "who": "lu", "dest": "bench", "from": 0, "to": 3}, {"do": "sit", "who": "lu", "from": 3, "to": 6}],
        "shots": [{"from": 0, "to": 3, "type": "wide"}, {"from": 3, "to": 6, "type": "medium", "of": "lu"}],
    }

    assert scene_plan.problems(plan, 6) is None
    plan["actions"][0]["dest"] = "bench2"
    assert "no spot 'bench2'" in scene_plan.problems(plan, 6)


@pytest.mark.parametrize("kind", ["shop", "reception"])
def test_the_general_sets_are_known_to_the_editor(kind):
    plan = podcast()
    plan["set"]["kind"] = kind
    plan["actors"][0]["at"] = {"shop": "clerk", "reception": "reception"}[kind]
    plan["actors"][1]["at"] = {"shop": "customer", "reception": "visitor"}[kind]

    assert scene_plan.problems(plan, 10) is None


def test_giving_needs_someone_to_give_to():
    plan = podcast()
    plan["actions"].append({"do": "give", "who": "ana", "at": "leo", "from": 2, "to": 3})
    assert scene_plan.problems(plan, 10) is None

    plan["actions"][-1]["at"] = "maria"
    assert "say who gets it" in scene_plan.problems(plan, 10)
    plan["actions"][-1].pop("at")
    assert "say who gets it" in scene_plan.problems(plan, 10)


def test_a_plan_becomes_a_page_the_theme_plays():
    page = scene_plan.page({"set": {"kind": "room", "brand": "A </script> B"}}, 8)

    assert "import { play } from 'theme'" in page and '"seconds": 8' in page
    assert "</script> B" not in page  # words cannot close the script early


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda p: p["shots"].__setitem__(0, {**p["shots"][0], "to": 2.0}), "should start at 2 s"),
        (lambda p: p["shots"].pop(), "the shots end at 8.2 s but the video is 10 s"),
        (lambda p: p.__setitem__("shots", [{"from": 0, "to": 10, "type": "wide"}]), "too static"),
        (lambda p: p["shots"][1].update(type="reaction", of="leo") or p["shots"][2].update(type="reaction", of="leo", over=None), "repeats shot 2"),
        (lambda p: p["shots"][0].update(to=5) or p["shots"][1].update({"from": 5}), "lasts 5 s"),
        (lambda p: p["actions"].clear(), "do nothing"),
        (lambda p: p["actors"][0].update(at="sofa"), "no spot 'sofa'"),
        (lambda p: p["shots"][1].update(type="dolly"), "type must be one of"),
        (lambda p: p["shots"][1].update(of="maria"), "nothing called 'maria'"),
        (lambda p: p["set"].update(kind="castle"), "set.kind 'castle' does not exist"),
        (lambda p: p["actions"].append({"do": "dance", "who": "ana"}), "'do' must be one of"),
        (lambda p: p["actions"].append({"do": "print", "who": "ana", "what": "copier"}), "no thing 'copier'"),
        (lambda p: p["shots"][2].pop("over"), "say whose shoulder"),
    ],
)
def test_the_editor_names_what_to_fix(change, said):
    plan = podcast()
    change(plan)

    found = scene_plan.problems(plan, 10)

    assert found and said in found and found.startswith("the scene plan needs fixing")


def test_everyone_in_the_scene_is_on_screen():
    plan = podcast()
    for shot in plan["shots"]:
        shot["of"] = "sign" if shot["type"] == "sign" else "ana"
        shot.pop("over", None)
        if shot["type"] == "overShoulder":
            shot["type"] = "medium"

    assert "leo is never on screen" in scene_plan.problems(plan, 10)


def test_the_plans_shots_are_the_storyboards_shots():
    plan = podcast()

    assert scene_plan.problems(plan, 10, spans(plan)) is None
    assert "one for one" in scene_plan.problems(plan, 10, [(0, 5), (5, 10)])


async def test_render_code_video_plays_a_plan_in_its_theme(monkeypatch):
    from src.video import overlay

    async def sheet(data, **_):
        return b"\x89PNG", overlay.VideoInfo(540, 960, 10.0, False)

    monkeypatch.setattr(overlay, "frame_sheet", sheet)
    plan = podcast()
    stored = {"Campana/storyboard.json": board(seconds=10, aspect_ratio="9:16", theme="blocks", shots=[
        {"start_seconds": a, "end_seconds": b, "shows": "x", "camera": "y"} for a, b in spans(plan)])}
    motion = FakeMotion()
    tool = tools(FakeFiles(stored=stored), motion)["RenderCodeVideo"]
    call = {"project": "Campana", "output_path": "pod", "summary": "Podcast", "plan": plan, "seconds": 10,
            "aspect_ratio": "9:16", "theme": "blocks", "storyboard_path": "storyboard.json"}

    assert await tool.check(**call) is None
    await tool.handler(**call)

    assert "play(" in motion.requests[0].html and motion.requests[0].theme == "blocks"


async def test_a_plan_needs_a_theme_and_not_html_too():
    plan = podcast()
    stored = {"Campana/storyboard.json": board(seconds=10, shots=[
        {"start_seconds": a, "end_seconds": b, "shows": "x", "camera": "y"} for a, b in spans(plan)])}
    tool = tools(FakeFiles(stored=stored), FakeMotion())["RenderCodeVideo"]
    call = {"project": "Campana", "output_path": "pod", "summary": "Podcast", "plan": plan, "seconds": 10,
            "storyboard_path": "storyboard.json"}

    assert "pass theme" in await tool.check(**call)
    stored["Campana/storyboard.json"] = board(seconds=10, theme="anime", shots=json.loads(stored["Campana/storyboard.json"])["shots"])
    assert "not both" in await tool.check(**call, theme="anime", html="<html></html>")


async def test_a_storyboard_drawn_from_a_bad_plan_is_refused_before_any_render():
    plan = podcast()
    plan["shots"] = [{"from": 0, "to": 10, "type": "wide"}]
    motion = FakeMotion()
    draw = tools(FakeFiles(), motion)["DrawStoryboard"]

    said = await draw.handler(project="Campana", kind="code", aspect_ratio="9:16", theme="blocks", plan=plan,
                              path="pod-storyboard.jpg", shots=[{"start_seconds": 0, "end_seconds": 10}])

    assert "too static" in said and motion.requests == []


def test_the_tools_take_a_plan():
    for schema in (RenderCodeVideo, DrawStoryboard):
        assert "plan" in schema.model_json_schema()["properties"]


def test_every_theme_serves_the_plan_engine():
    for module in ("plan.js", "director.js", "interior.js", "world.js"):
        assert library(f"{motion_config.THEME_BASE}{module}") is not None
    for key in themes.KEYS:
        source = (themes.FOLDER.parent.parent / "motion" / "vendor" / "themes" / f"{key}.js").read_text(encoding="utf-8")
        assert "export const play" in source


def test_the_names_the_editor_knows_are_the_engines():
    vendor = themes.FOLDER.parent.parent / "motion" / "vendor" / "themes"
    plan_js = (vendor / "plan.js").read_text(encoding="utf-8")
    director_js = (vendor / "director.js").read_text(encoding="utf-8")
    interior_js = (vendor / "interior.js").read_text(encoding="utf-8")
    for action in scene_plan.ACTIONS:
        assert f"'{action}'" in plan_js
    for shot in scene_plan.SHOT_TYPES:
        assert f"'{shot}'" in director_js
    for move in scene_plan.MOVES:
        assert f"'{move}'" in director_js
    for kind in scene_plan.SETS:
        if kind != "street":
            assert re.search(rf"\b{kind}\b", interior_js)
    for kind in scene_plan.PROP_KINDS:
        assert re.search(rf"\b{kind}\b", interior_js)


def test_the_sign_can_take_the_brands_colours():
    plan = podcast()
    plan["set"]["sign"] = {"background": "#ff8a00", "color": "#2b1700"}
    assert scene_plan.problems(plan, 10) is None

    plan["set"]["sign"] = {"background": "orange", "glow": "#ffffff"}
    found = scene_plan.problems(plan, 10)
    assert "set.sign.background must be a hex colour" in found and "set.sign.glow is not a setting" in found

    plan["set"]["sign"] = "orange"
    assert "set.sign must be" in scene_plan.problems(plan, 10)


def test_any_material_can_be_repainted_and_a_wrong_paint_is_named():
    plan = podcast()
    plan["set"]["paint"] = {"wall": "#ff8a00", "floor": "#222222"}
    plan["paints"] = [{"of": "desk", "wood": "#aa5500"}]
    plan["props"] = [*plan.get("props", []), {"id": "extra", "kind": "plant", "at": [0, 1], "paint": {"leaves": "#00aa00"}}]
    assert scene_plan.problems(plan, 10) is None

    plan["set"]["paint"] = {"glass": "#ff8a00", "wall": "red"}
    plan["paints"] = [{"wood": "#aa5500"}]
    found = scene_plan.problems(plan, 10)
    assert "'glass' is not a material" in found and "set.paint.wall must be a hex" in found and "say which thing with of" in found
