"""RenderCodeVideo: the scene goes to the motion service, the mp4 comes back into the project
with frames to check; and the service's own page preparation and client."""

import io
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from helpers import FakeBucketStore, make_tool_ports
from PIL import Image

from src.assistants.context import ToolContext
from src.background import config as background_config
from src.core.exceptions import NotFoundError
from src.motion import config as motion_config
from src.motion.page import library, prepare
from src.motion.schemas import VideoRequest
from src.motion_client.client import HttpMotion, MotionUnavailable, UnavailableMotion
from src.video import overlay, themes
from src.video import tools as video_tools
from src.video.tool_schemas import RenderCodeVideo

MP4 = b"\x00\x00\x00\x18ftypmp42 scene"
SCENE = "<html><head></head><body><script type='module'>import * as THREE from 'three'</script></body></html>"


BOARD = {
    "approved_by_user": True, "title": "Cube", "kind": "code", "seconds": 5, "aspect_ratio": "16:9", "theme": None,
    "look": "clean", "shots": [{"start_seconds": 0, "end_seconds": 5, "shows": "A cube spins", "camera": "still"}],
}


def board(**changes):
    return json.dumps({**BOARD, **changes}).encode()


class FakeFiles:
    def __init__(self, existing=(), stored=None):
        self.existing, self.written = set(existing), {}
        # what can be read back: an approved storyboard for the usual call, unless a test says otherwise
        self.stored = {"Campana/storyboard.json": board()} if stored is None else stored

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def source(self, project, path):
        return project, path

    async def read_bytes(self, project, path, limit=None):
        key = f"{project.name}/{path}"
        if key in self.stored:
            return SimpleNamespace(name=path), self.stored[key]
        if key in self.written:
            return SimpleNamespace(name=path), self.written[key][0]
        raise NotFoundError("no such file")

    async def entry(self, project, path):
        if f"{project.name}/{path}" in self.existing:
            return video_tools.ProjectFile.__new__(video_tools.ProjectFile)
        raise NotFoundError("no such file")

    async def write(self, project, path, content, overwrite=False, content_type=None):
        self.written[f"{project.name}/{path}"] = (content, content_type)
        return SimpleNamespace(size_bytes=len(content))


class FakeMotion:
    def __init__(self, error=None):
        self.requests: list[VideoRequest] = []
        self.error = error

    async def video(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return MP4


def tools(files, motion):
    context = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    return video_tools.build_local(context, motion)


@pytest.fixture
def frames(monkeypatch):
    async def sheet(data, **_):
        out = io.BytesIO()
        Image.new("RGB", (30, 20), "white").save(out, "PNG")
        return out.getvalue(), overlay.VideoInfo(1280, 720, 5.0, False)

    monkeypatch.setattr(overlay, "frame_sheet", sheet)


def ask(**more):
    return {
        "project": "Campana", "output_path": "intro", "summary": "A cube spins", "html": SCENE, "seconds": 5,
        "storyboard_path": "storyboard.json", **more,
    }


async def test_the_scene_is_rendered_saved_as_mp4_and_comes_back_with_frames(frames):
    files, motion = FakeFiles(), FakeMotion()

    result = await tools(files, motion)["RenderCodeVideo"].handler(**ask())

    assert files.written == {"Campana/intro.mp4": (MP4, "video/mp4")}
    sent = motion.requests[0]
    assert (sent.width, sent.height, sent.fps, sent.seconds, sent.html) == (1280, 720, 30, 5, SCENE)
    assert result.text.startswith("Saved Campana/intro.mp4") and "INCOMPLETE" in result.text
    assert "storyboard" in result.text and len(result.images) == 1


@pytest.mark.parametrize(
    ("aspect", "resolution", "size"),
    [("16:9", "720p", (1280, 720)), ("9:16", "720p", (720, 1280)), ("1:1", "1080p", (1080, 1080)), ("16:9", "1080p", (1920, 1080))],
)
async def test_the_shape_and_resolution_set_the_size(frames, aspect, resolution, size):
    motion = FakeMotion()

    await tools(FakeFiles(), motion)["RenderCodeVideo"].handler(**ask(aspect_ratio=aspect, resolution=resolution))

    assert (motion.requests[0].width, motion.requests[0].height) == size


async def test_an_existing_video_is_not_replaced_unless_asked(frames):
    files, motion = FakeFiles(existing={"Campana/intro.mp4"}), FakeMotion()
    handler = tools(files, motion)["RenderCodeVideo"].handler

    refused = await handler(**ask())

    assert "already exists" in refused and motion.requests == [] and files.written == {}

    replaced = await handler(**ask(overwrite=True))

    assert "Campana/intro.mp4" in files.written and len(motion.requests) == 1 and replaced.text.startswith("Saved")


async def test_a_scene_that_fails_is_the_pages_own_error_and_saves_nothing(frames):
    files = FakeFiles()
    motion = FakeMotion(ValueError("the page never defined window.renderFrame(seconds). The page reported: boom"))

    result = await tools(files, motion)["RenderCodeVideo"].handler(**ask())

    assert "boom" in result and "call again" in result and files.written == {}


async def test_an_unavailable_service_says_so_and_saves_nothing(frames):
    files = FakeFiles()

    result = await tools(files, FakeMotion(MotionUnavailable("down")))["RenderCodeVideo"].handler(**ask())

    assert "motion service" in result and files.written == {}


async def test_the_call_is_always_put_to_the_user_with_what_it_shows():
    tool = tools(FakeFiles(), FakeMotion())["RenderCodeVideo"]

    assert tool.requires_approval and tool.always_ask
    preview = tool.preview(**ask(aspect_ratio="9:16"))
    assert "intro.mp4" in preview and "5 s" in preview and "9:16" in preview and "A cube spins" in preview
    assert "import * as THREE" not in preview


def test_only_a_background_task_has_it():
    assert "RenderCodeVideo" in background_config.TOOLS
    assert "RenderCodeVideo" in video_tools.LOCAL_NAMES


def test_the_page_gets_the_import_map_before_its_scripts():
    assert prepare(SCENE).index("importmap") < prepare(SCENE).index("<script type='module'>")
    assert prepare("<p>x</p>").startswith('<script type="importmap">')
    assert "refresh" not in prepare('<head><meta http-equiv="refresh" content="0;url=https://x"></head>')


def test_a_video_longer_or_taller_than_the_limits_is_refused():
    with pytest.raises(ValueError):
        VideoRequest(html="x", width=1280, height=720, seconds=motion_config.MAX_SECONDS + 1)
    with pytest.raises(ValueError):
        VideoRequest(html="x", width=1280, height=3000, seconds=5)
    with pytest.raises(ValueError):
        RenderCodeVideo(**ask(seconds=31))


async def test_the_client_sends_the_secret_and_returns_the_bytes():
    seen = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["secret"] = request.headers["X-Motion-Secret"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=MP4)

    client = HttpMotion("http://motion:8200", "s3cret", httpx.MockTransport(handle))

    assert await client.video(VideoRequest(html="x", width=640, height=360, seconds=1)) == MP4
    assert seen["secret"] == "s3cret" and seen["body"]["width"] == 640


async def test_the_client_tells_a_page_problem_from_a_service_that_is_down():
    page = HttpMotion("http://m", "s", httpx.MockTransport(lambda r: httpx.Response(422, json={"detail": "boom in scene"})))
    down = HttpMotion("http://m", "s", httpx.MockTransport(lambda r: httpx.Response(503, text="no secret")))
    request = VideoRequest(html="x", width=640, height=360, seconds=1)

    with pytest.raises(ValueError, match="boom in scene"):
        await page.video(request)
    with pytest.raises(MotionUnavailable):
        await down.video(request)
    with pytest.raises(MotionUnavailable):
        await UnavailableMotion().video(request)


async def test_a_service_that_breaks_on_its_side_is_not_blamed_on_the_scene_and_names_no_error():
    from src.motion_client.client import MotionFailed

    broken = HttpMotion("http://m", "s", httpx.MockTransport(lambda r: httpx.Response(500, json={"detail": "x"})))
    with pytest.raises(MotionFailed):
        await broken.video(VideoRequest(html="x", width=640, height=360, seconds=1))

    said = await tools(FakeFiles(), FakeMotion(error=MotionFailed("500"))).get("RenderCodeVideo").handler(**ask())

    assert said == video_tools.MOTION_FAILED and "Error" not in said and "do not change the code" in said


def test_every_video_size_has_even_sides_as_h264_requires():
    for shape in video_tools.SCENE_SIZES:
        for resolution in video_tools.SCENE_SHORT_SIDE:
            width, height = video_tools._scene_size(shape, resolution)
            assert width % 2 == 0 and height % 2 == 0, (shape, resolution, width, height)
    assert video_tools._scene_size("9:16", "480p") == (480, 854)


async def test_a_theme_goes_to_the_service_and_is_named_in_the_approval(frames):
    motion = FakeMotion()
    tool = tools(FakeFiles(), motion)["RenderCodeVideo"]

    await tool.handler(**ask(theme="anime"))

    assert motion.requests[0].theme == "anime"
    assert "tema Anime" in tool.preview(**ask(theme="anime"))
    assert "tema" not in tool.preview(**ask())


async def test_a_theme_guide_is_read_before_the_scene_is_written():
    read = tools(FakeFiles(), FakeMotion())["ReadVideoTheme"]

    guide = await read.handler(theme="neon")

    assert guide.startswith('THEME neon ("Neón retro")') and "window.renderFrame" in guide and "from 'theme'" in guide
    assert not read.requires_approval and not read.always_ask
    assert "No theme named" in await read.handler(theme="lego")


def test_every_theme_has_its_module_its_guide_and_a_place_in_the_schema():
    assert themes.KEYS == motion_config.THEMES
    for key in themes.KEYS:
        assert library(f"{motion_config.THEME_BASE}{key}.js") is not None
        guide = themes.guide(key)
        assert f"THEME {key}" in guide
        if key != "brand":
            assert "createStage" in guide and "renderFrame" in guide
    assert library(f"{motion_config.THEME_BASE}common.js") is not None
    assert set(RenderCodeVideo.model_json_schema()["properties"]["theme"]["anyOf"][0]["enum"]) == set(themes.KEYS)


def test_a_scene_may_load_only_what_is_bundled():
    base = motion_config.THEME_BASE
    assert library(motion_config.THREE_URL) is not None
    for url in (f"{base}../config.py", f"{base}nothing.js", f"{base}x/../anime.js?y", "https://example.com/three.js", "file:///etc/passwd"):
        assert library(url) is None


def test_the_theme_is_only_in_the_import_map_when_asked_for():
    assert '"theme"' not in prepare(SCENE)
    mapped = prepare(SCENE, "blocks")
    assert f'"theme": "{motion_config.THEME_BASE}blocks.js"' in mapped and '"three"' in mapped
    with pytest.raises(ValueError):
        VideoRequest(html="x", width=640, height=360, seconds=1, theme="lego")


def test_without_a_motion_service_the_tools_are_not_offered_at_all():
    offered = tools(FakeFiles(), UnavailableMotion())

    assert "RenderCodeVideo" not in offered and "ReadVideoTheme" not in offered
    assert "ComposeVideo" in offered
    assert video_tools.motion_available(FakeMotion()) and not video_tools.motion_available(UnavailableMotion())


async def test_a_task_folder_never_refuses_a_name_it_already_holds():
    clip = b"\x00\x00\x00\x18ftypmp42 clip"
    for project, path in ((".the_way", "tasks/x-1/out.mp4"), ("Campana", "out.mp4")):
        files = FakeFiles(existing={f"{project}/{path}"}, stored={f"{project}/in.mp4": clip})
        tool = tools(files, FakeMotion())["RemoveVideoAudio"]

        said = await tool.handler(project=project, video_path="in.mp4", output_path=path)

        assert ("already exists" in said) == (project != ".the_way"), project
