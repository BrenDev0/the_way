"""The storyboard every video starts from, the checks made before the user is asked, what
the user writes in an approval box, and background music."""

import json
from pathlib import Path
from uuid import uuid4

from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import Credential, ToolContext
from src.core.llm.domain import ToolCall
from src.core.tools.domain import REDIRECTED, Decision, Tool
from src.core.tools.executor import Executor
from src.core.tools.gates import AutoApproveGate
from src.video import sound, storyboard
from src.video import tools as video_tools
from src.video.tool_schemas import CreateStoryboard
from tests.unit.video.test_video_scene import SCENE, FakeFiles, FakeMotion, ask, board


def shots(*spans):
    return [{"start_seconds": a, "end_seconds": b, "shows": f"shot {a}-{b}", "camera": "follows her"} for a, b in spans]


def plan(**more):
    return {
        "project": "Campana", "path": "storyboard.json", "pictures_path": "storyboard.jpg", "title": "Paseo",
        "kind": "code", "seconds": 10,
        "aspect_ratio": "9:16", "theme": "blocks", "brand_name": "Soullens Studios", "look": "bright toy bricks",
        "shots": shots((0, 6), (6, 8), (8, 10)), **more,
    }


def context(files, fal=False):
    return ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(),
        credentials={"fal": Credential("key")} if fal else {}, llm_factory=None,  # type: ignore[arg-type]
    )


# -- the storyboard itself ----------------------------------------------------------------------


def test_a_storyboard_whose_shots_run_back_to_back_to_the_end_is_shown_to_the_user():
    assert storyboard.problems(plan()) is None


def test_a_gap_an_overlap_or_a_wrong_end_is_sent_back_before_anyone_is_asked():
    gap = storyboard.problems(plan(shots=shots((0, 5), (6, 10))))
    short = storyboard.problems(plan(shots=shots((0, 4), (4, 8))))
    backwards = storyboard.problems(plan(shots=shots((0, 6), (6, 5), (5, 10))))

    assert "shot 2 starts at 6s but shot 1 ends at 5s" in gap
    assert "the last shot ends at 8s but the video is 10s" in short
    assert "ends (5s) before it starts" in backwards


def test_a_storyboard_missing_what_a_shot_shows_is_refused_with_what_is_wrong():
    broken = plan(shots=[{"start_seconds": 0, "end_seconds": 10, "camera": "x"}])

    assert "shots.0.shows" in storyboard.problems(broken)


def test_the_user_reads_every_shot_the_words_on_screen_the_brand_and_the_music():
    preview = storyboard.preview(**plan(
        music="upbeat lo-fi", adjustment_reason="Cambié «sls» por «Soullens Studios».",
        shots=[*shots((0, 8)), {"start_seconds": 8, "end_seconds": 10, "shows": "Entra a la tienda", "camera": "la sigue",
                                "on_screen_text": ["En el letrero sobre la puerta: Soullens Studios"]}],
    ))

    assert preview.startswith("CAMBIOS DESDE LA VERSIÓN ANTERIOR: Cambié «sls» por «Soullens Studios».")
    assert "Marca en pantalla: Soullens Studios" in preview and "Música: upbeat lo-fi" in preview
    assert "TOMA 2 · 8–10 s" in preview and "Texto: En el letrero sobre la puerta: Soullens Studios" in preview
    assert "tema Bloques" in preview and "Locución: ninguna" in preview


async def test_once_approved_it_is_saved_for_the_video_tools_and_people_to_read():
    files = FakeFiles(existing={"Campana/storyboard.jpg"}, stored={})
    tool = video_tools.build_local(context(files), FakeMotion())["CreateStoryboard"]

    said = await tool.handler(**plan())

    saved = json.loads(files.written["Campana/storyboard.json"][0])
    assert saved["approved_by_user"] is True and saved["brand_name"] == "Soullens Studios" and len(saved["shots"]) == 3
    assert "TOMA 3" in files.written["Campana/storyboard.md"][0].decode()
    assert "APPROVED" in said and "storyboard_path='storyboard.json'" in said
    assert tool.always_ask and await tool.check(**plan()) is None
    assert "Imágenes: Campana/storyboard.jpg" in files.written["Campana/storyboard.md"][0].decode()


# -- the storyboard's pictures --------------------------------------------------------------------


async def test_a_storyboard_without_its_drawn_pictures_is_sent_back_before_the_user_is_asked():
    tool = video_tools.build_local(context(FakeFiles(stored={})), FakeMotion())["CreateStoryboard"]

    missing = await tool.check(**plan())
    not_a_picture = await tool.check(**plan(pictures_path="storyboard.json"))

    assert "DrawStoryboard" in missing and "DrawStoryboard" in not_a_picture


def test_the_user_sees_the_pictures_and_the_shape_in_plain_words():
    preview = storyboard.preview(**plan())

    assert f"{storyboard.PICTURE_LINE}Campana/storyboard.jpg" in preview.split("\n")
    assert "vertical 9:16" in preview


async def test_a_code_videos_pictures_are_the_scene_itself_at_the_middle_of_each_shot(monkeypatch):
    from src.video import overlay

    taken = {}

    async def probe(data):
        return overlay.VideoInfo(480, 854, 0.25, False)  # three stills at 12 fps

    async def sheet(data, moments=None, label=None, **_):
        taken["labels"] = [label(second) for second in moments(0.25)]
        return b"sheet", None

    monkeypatch.setattr(overlay, "probe_bytes", probe)
    monkeypatch.setattr(overlay, "frame_sheet", sheet)
    files, motion = FakeFiles(stored={}), FakeMotion()
    tool = video_tools.build_local(context(files), motion)["DrawStoryboard"]

    said = await tool.handler(
        project="Campana", kind="code", aspect_ratio="9:16", html=SCENE, theme="blocks",
        shots=[{"start_seconds": a, "end_seconds": b} for a, b in ((0, 6), (6, 8), (8, 10))],
    )

    assert motion.requests[0].times == [3, 7, 9] and motion.requests[0].seconds == 10
    assert motion.requests[0].height > motion.requests[0].width  # vertical, like the video
    assert taken["labels"] == ["TOMA 1 · 0-6 s", "TOMA 2 · 6-8 s", "TOMA 3 · 8-10 s"]
    assert files.written["Campana/storyboard.jpg"][0] == b"sheet"
    assert said.images and "pictures_path='storyboard.jpg'" in said.text


async def test_a_generated_videos_pictures_are_sketched_from_each_shots_prompt(monkeypatch):
    import io

    from PIL import Image

    from src.video import sketches

    asked = {}

    async def make(secret, prompts, aspect_ratio, should_stop=None):
        asked.update(prompts=prompts, aspect=aspect_ratio)
        out = io.BytesIO()
        Image.new("RGB", (90, 160), "gray").save(out, "JPEG")
        return [out.getvalue()] * len(prompts)

    monkeypatch.setattr(sketches, "make", make)
    files = FakeFiles(stored={})
    tool = video_tools.build_local(context(files, fal=True), FakeMotion())["DrawStoryboard"]

    said = await tool.handler(
        project="Campana", kind="generated", aspect_ratio="9:16",
        shots=[{"start_seconds": 0, "end_seconds": 5, "prompt": "a street"}, {"start_seconds": 5, "end_seconds": 8, "prompt": "a door"}],
    )

    assert asked == {"prompts": ["a street", "a door"], "aspect": "9:16"}
    assert Image.open(io.BytesIO(files.written["Campana/storyboard.jpg"][0])).format == "JPEG"
    assert said.images


async def test_pictures_that_cannot_be_drawn_say_why_without_drawing():
    motion = FakeMotion()
    tool = video_tools.build_local(context(FakeFiles(stored={})), motion)["DrawStoryboard"]

    no_scene = await tool.handler(project="Campana", kind="code", aspect_ratio="9:16", shots=[{"start_seconds": 0, "end_seconds": 5}])
    no_prompt = await tool.handler(project="Campana", kind="generated", aspect_ratio="9:16", shots=[{"start_seconds": 0, "end_seconds": 5}])

    assert "pass the plan (or html)" in no_scene and "needs its prompt" in no_prompt and not motion.requests


def test_the_motion_service_draws_only_the_moments_asked_for():
    import pytest

    pytest.importorskip("playwright")  # the motion service's own image
    from src.motion.capture import moments
    from src.motion.schemas import VideoRequest

    stills = VideoRequest(html="x", width=480, height=854, fps=12, seconds=10, times=[3, 7, 12])
    clip = VideoRequest(html="x", width=480, height=854, fps=12, seconds=1)

    assert moments(stills) == [3, 7, 10] and len(moments(clip)) == 12


# -- videos follow an approved storyboard ---------------------------------------------------------


async def test_a_code_video_with_no_approved_storyboard_is_refused_before_the_user_is_asked():
    tools = video_tools.build_local(context(FakeFiles(stored={})), FakeMotion())

    missing = await tools["RenderCodeVideo"].check(**ask())
    unapproved = await video_tools.build_local(
        context(FakeFiles(stored={"Campana/storyboard.json": b'{"shots": [1]}'})), FakeMotion()
    )["RenderCodeVideo"].check(**ask())

    assert "no approved storyboard" in missing and "CreateStoryboard" in missing
    assert "never approved" in unapproved


async def test_a_code_video_that_does_not_match_its_storyboard_is_refused():
    check = video_tools.build_local(context(FakeFiles()), FakeMotion())["RenderCodeVideo"].check

    assert await check(**ask()) is None
    wrong = await check(**ask(seconds=8, aspect_ratio="9:16", theme="anime"))
    assert "5 s long and this call asks for 8 s" in wrong and "16:9 and this call asks for 9:16" in wrong
    assert "its theme is none and this call asks for anime" in wrong


async def test_words_laid_over_the_canvas_as_html_are_refused():
    check = video_tools.build_local(context(FakeFiles()), FakeMotion())["RenderCodeVideo"].check
    overlay = "<html><body><h1>Soullens Studios</h1><script type='module'>import * as THREE from 'three'</script></body></html>"
    scripted = SCENE.replace("from 'three'", "from 'three'; label.textContent = 'Soullens Studios'")
    cleared = SCENE.replace("from 'three'", "from 'three'; document.body.innerHTML = ''")

    assert "signText" in await check(**ask(html=overlay))
    assert "HTML" in await check(**ask(html=scripted))
    assert await check(**ask(html=cleared)) is None


async def test_a_generated_clip_must_be_shots_of_an_approved_generated_storyboard():
    files = FakeFiles(stored={"Campana/storyboard.json": board(kind="generated", aspect_ratio="9:16", shots=shots((0, 5), (5, 10)))})
    check = video_tools.build(context(files, fal=True))["GenerateVideo"].check
    call = {"project": "Campana", "prompt": "a street", "output_path": "a.mp4", "storyboard_path": "storyboard.json"}

    assert await check(**call, shots=[1], aspect_ratio="9:16") is None
    assert "not 3" in await check(**call, shots=[3], aspect_ratio="9:16")
    assert "this clip is asked as 16:9" in await check(**call, shots=[1], aspect_ratio="16:9")
    assert "no approved storyboard" in await check(**{**call, "storyboard_path": "nope.json"}, shots=[1])


def test_the_approval_of_a_video_names_the_storyboard_and_shots_it_follows():
    preview = video_tools._preview_generate(
        project="Campana", prompt="a street", output_path="a", storyboard_path="storyboard.json", shots=[2, 3]
    )

    assert "Sigue el guion aprobado: storyboard.json, tomas 2, 3" in preview


def test_every_shot_is_found_by_its_second_for_the_frame_labels():
    saved = {"shots": shots((0, 6), (6, 8), (8, 10))}

    assert [storyboard.at_second(saved, s) for s in (0.5, 6.0, 7.9, 9.5)] == [1, 2, 2, 3]


# -- the executor: checks before asking, and words in the approval box ---------------------------


class Asked(AutoApproveGate):
    def __init__(self, decision=None):
        self.asked, self.decision = [], decision

    async def decide(self, requests):
        self.asked += [r.call.name for r in requests]
        return tuple(self.decision or Decision(approved=True) for _ in requests)


def video_tool(ran, check=None):
    async def handler(**_):
        ran.append(True)
        return "made"

    return {"CreateStoryboard": Tool(schema=CreateStoryboard, handler=handler, requires_approval=True, always_ask=True, check=check)}


async def test_a_call_its_check_refuses_is_sent_back_without_asking_the_user_or_running():
    ran: list[bool] = []
    gate = Asked()
    executor = Executor(video_tool(ran, check=lambda **_: "the timeline has a gap"), gate)

    (result,) = await executor.execute([ToolCall(id="c1", name="CreateStoryboard", args={})])

    assert gate.asked == [] and ran == [] and result.failed
    assert result.content == "NOT RUN, nothing was asked or made: the timeline has a gap"


async def test_words_written_in_the_approval_box_are_never_dropped_whichever_button_was_pressed():
    for approved in (True, False):
        ran: list[bool] = []
        decision = Decision(approved=approved, feedback="  cambia 'sls' a 'Soullens Studios' y agrega música  ")
        executor = Executor(video_tool(ran), Asked(decision))

        (result,) = await executor.execute([ToolCall(id="c1", name="CreateStoryboard", args={})])

        assert ran == []
        assert result.content == REDIRECTED.format(feedback="cambia 'sls' a 'Soullens Studios' y agrega música")
        assert "apply EVERY one of them" in result.content and "make the call again" in result.content


async def test_an_approval_with_nothing_written_runs_the_call():
    ran: list[bool] = []

    (result,) = await Executor(video_tool(ran), Asked(Decision(approved=True, feedback="   "))).execute(
        [ToolCall(id="c1", name="CreateStoryboard", args={})]
    )

    assert ran == [True] and result.content == "made"


# -- music --------------------------------------------------------------------------------------


def test_music_under_a_voice_dips_while_it_speaks_and_is_cut_to_the_clip():
    command = sound.music_command(Path("clip.mp4"), Path("song.mp3"), 10.0, True, 0.3, Path("out.mp4"))
    graph = command[command.index("-filter_complex") + 1]

    assert "sidechaincompress" in graph and "volume=0.300" in graph and "atrim=0:10.000" in graph
    assert "afade=t=out:st=8.500:d=1.500" in graph
    assert command[command.index("-stream_loop") + 1] == "-1" and "10.000" in command


def test_a_track_of_noise_is_told_from_music_by_how_often_it_crosses_zero():
    report = "[Parsed_astats_0] Zero crossings rate: 0.069\n[Parsed_astats_0] Overall\n[Parsed_astats_0] Zero crossings rate: {}\n"

    assert sound.zero_crossings(report.format("0.26")) == 0.26 > video_tools.config.MUSIC_MAX_ZERO_CROSSINGS
    assert sound.zero_crossings(report.format("0.07")) < video_tools.config.MUSIC_MAX_ZERO_CROSSINGS
    assert sound.zero_crossings("no stats") is None
    assert "/base/" not in video_tools.config.MUSIC_ENDPOINT  # the raw fine-tuning checkpoint made noise


def test_music_on_a_silent_clip_plays_at_a_normal_level():
    command = sound.music_command(Path("clip.mp4"), Path("song.mp3"), 6.0, False, 0.3, Path("out.mp4"))
    graph = command[command.index("-filter_complex") + 1]

    assert "sidechaincompress" not in graph and "volume=" not in graph and "loudnorm=I=-16" in graph


async def test_music_needs_either_a_description_or_a_file_and_a_key_to_make_one():
    no_key = video_tools.build_local(context(FakeFiles()), FakeMotion())["AddMusicToVideo"]
    keyed = video_tools.build_local(context(FakeFiles(), fal=True), FakeMotion())["AddMusicToVideo"]

    assert "exactly one" in no_key.check(video_path="a.mp4")
    assert "exactly one" in no_key.check(video_path="a.mp4", prompt="pop", music_path="song.mp3")
    assert "fal key" in no_key.check(video_path="a.mp4", prompt="pop")
    assert no_key.check(video_path="a.mp4", music_path="song.mp3") is None
    assert keyed.check(video_path="a.mp4", prompt="pop") is None
    assert keyed.always_ask and "instrumental" in keyed.preview(video_path="a.mp4", prompt="pop")


def test_the_storyboard_and_music_are_tools_of_the_background_worker_only():
    assert {"CreateStoryboard", "AddMusicToVideo"} <= set(video_tools.LOCAL_NAMES)


def test_the_background_worker_may_use_every_video_tool():
    # a worker told to make a storyboard but not given the tool writes the JSON by hand, and the
    # render then refuses it as unapproved -- every video tool must be on the worker's list
    from src.background import config as background_config
    from src.video import tools as video_tools

    missing = set(video_tools.NAMES + video_tools.LOCAL_NAMES) - background_config.TOOLS
    assert not missing, missing


def test_a_voiceover_that_cannot_be_said_in_the_video_is_refused_before_anything_is_made():
    long = ["Diciembre llegó con algo grande en SLS y queremos que lo aproveches desde hoy mismo.", "Aprovecha el veinte por ciento de descuento durante todo diciembre en tus episodios y tu edición."]
    refused = storyboard.problems(plan(voiceover=long))

    assert refused and "voiceover has 31 words" in refused and "10 s holds about 20" in refused and "cut 11 words" in refused and "run back to back" not in refused
    assert storyboard.problems(plan(voiceover=["Diciembre llegó a SLS.", "Veinte por ciento de descuento todo el mes."])) is None
    assert storyboard.problems(plan(voiceover=[])) is None


def test_the_hidden_workspace_is_never_shown_in_what_the_user_is_asked_to_approve():
    hidden = video_tools._describe_scene(".the_way", "tasks/crear-reel-153d5093/sls-base", seconds=10)
    music = video_tools._describe_music(".the_way", "tasks/crear-reel-153d5093/sls-base.mp4")
    board = storyboard.describe(".the_way", "tasks/crear-reel-153d5093/board.json", "SLS")

    assert hidden == "generar un video con código (sls-base.mp4)" and music == "poner música de fondo en sls-base.mp4"
    assert board == "aprobar el guion del video «SLS»"
    assert ".the_way" not in hidden + music + board and "tasks/" not in hidden + music + board
    assert video_tools._describe_scene("Borradores", "reel", seconds=10) == "generar un video con código en Borradores: reel.mp4"
    assert storyboard.describe("Borradores", "board.json", "SLS") == "aprobar el guion del video «SLS» en Borradores: board.json"
