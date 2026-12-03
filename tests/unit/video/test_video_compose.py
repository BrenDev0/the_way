import io
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports
from PIL import Image

from src.assistants.context import ToolContext
from src.background import config as background_config
from src.core.exceptions import NotFoundError
from src.video import compose, overlay
from src.video import tools as video_tools
from src.video.tool_schemas import ComposeVideo


def picture(color="red", size=(64, 48), mode="RGB"):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def ffmpeg(monkeypatch):
    state = SimpleNamespace(calls=[], code=0, seconds=6.0)

    async def fake(args, timeout):
        state.calls.append(args)
        if args[0] == "ffprobe":
            found = {"streams": [{"codec_type": "video", "width": 480, "height": 848}], "format": {"duration": str(state.seconds)}}
            return 0, json.dumps(found).encode(), b""
        if state.code == 0:
            Path(args[-1]).write_bytes(b"result mp4")
        return state.code, b"", b"boom: bad filter"

    monkeypatch.setattr(overlay, "execute", fake)
    return state


class FakeFiles:
    def __init__(self, existing=(), missing=(), data=None):
        self.existing, self.missing, self.written = set(existing), set(missing), {}
        self.data = data or {}

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def source(self, project, path):
        if path.startswith("project:"):
            name, _, inner = path.removeprefix("project:").partition("/")
            return SimpleNamespace(name=name), inner
        return project, path

    async def entry(self, project, path):
        if f"{project.name}/{path}" in self.existing:
            return video_tools.ProjectFile.__new__(video_tools.ProjectFile)
        raise NotFoundError("no such folder")

    async def read_bytes(self, project, path, limit):
        if path in self.missing:
            raise NotFoundError("no such file")
        return SimpleNamespace(name=path), self.data.get(path, picture())

    async def write(self, project, path, content, overwrite=False, content_type=None):
        self.written[f"{project.name}/{path}"] = (content, content_type)
        return SimpleNamespace(size_bytes=len(content))


def tools(files):
    ctx = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    return video_tools.build_local(ctx)


def shots(*seconds, video=False):
    return [compose.Shot(Path(f"/tmp/scene{i}"), s, video) for i, s in enumerate(seconds)]


def text_of(result):
    return getattr(result, "text", result)


def test_scenes_are_cut_one_after_another():
    command = compose.command(shots(3, 3, 3), 1080, 1920, "cover", "none", "cut", 0.5, Path("out.mp4"))

    graph = command[command.index("-filter_complex") + 1]
    assert command.count("-i") == 3 and command.count("-loop") == 3
    assert "[v0][v1][v2]concat=n=3:v=1:a=0[out]" in graph
    assert "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920" in graph
    assert "-an" in command and command[-1] == "out.mp4"


def test_a_fade_overlaps_each_cut_by_its_length():
    command = compose.command(shots(3, 4, 5), 1920, 1080, "cover", "none", "fade", 0.5, Path("out.mp4"))

    graph = command[command.index("-filter_complex") + 1]
    assert "[v0][v1]xfade=transition=fade:duration=0.500:offset=2.500[x1]" in graph
    assert "[x1][v2]xfade=transition=fade:duration=0.500:offset=6.000[out]" in graph


def test_a_zoom_pushes_each_picture_in_and_reads_it_once():
    command = compose.command(shots(2), 1080, 1080, "cover", "zoom", "cut", 0, Path("out.mp4"))

    graph = command[command.index("-filter_complex") + 1]
    assert "zoompan=z='1+0.15*on/60'" in graph and "d=60:s=1080x1080" in graph
    assert "-loop" not in command and "[v0]null[out]" in graph


def test_a_clip_is_trimmed_to_the_seconds_given_and_a_contain_fit_pads_it():
    command = compose.command(shots(4, video=True), 1920, 1080, "contain", "zoom", "cut", 0, Path("out.mp4"))

    graph = command[command.index("-filter_complex") + 1]
    assert command[command.index("-t") + 1] == "4.000" and "-loop" not in command
    assert "force_original_aspect_ratio=decrease,pad=1920:1080" in graph and "zoompan" not in graph


async def test_every_picture_is_joined_and_the_reply_lists_them_all(ffmpeg):
    files = FakeFiles()

    result = await tools(files)["ComposeVideo"].handler(
        project="Campana",
        scenes=[{"source_path": "a.png", "seconds": 2}, {"source_path": "b.jpg"}, {"source_path": "project:Otro/c.webp", "seconds": 4}],
        output_path="video.mp4",
        aspect_ratio="9:16",
        transition="fade",
    )

    command = next(call for call in ffmpeg.calls if "-filter_complex" in call)
    assert command.count("-i") == 3 and "1080:1920" in command[command.index("-filter_complex") + 1]
    assert files.written == {"Campana/video.mp4": (b"result mp4", "video/mp4")}
    reply = text_of(result)
    assert "ALL of them used" in reply and "1. a.png (picture, 2.0s)" in reply
    assert "2. b.jpg (picture, 3.0s)" in reply and "3. c.webp (picture, 4.0s)" in reply
    assert "8.0s" in reply  # 2 + 3 + 4 less two half-second fades


async def test_a_clip_is_used_whole_unless_shorter_seconds_are_asked(ffmpeg):
    ffmpeg.seconds = 6.0
    files = FakeFiles(data={"clip.mp4": b"mp4"})

    result = await tools(files)["ComposeVideo"].handler(
        project="Campana", scenes=[{"source_path": "clip.mp4"}, {"source_path": "p.png", "seconds": 2}], output_path="v.mp4"
    )

    assert "1. clip.mp4 (clip, 6.0s)" in text_of(result) and "8.0s" in text_of(result)
    trim = next(call for call in ffmpeg.calls if call[0] == "ffmpeg")
    assert trim[trim.index("-t") + 1] == "6.000"


async def test_a_source_that_cannot_be_read_saves_nothing(ffmpeg):
    files = FakeFiles(missing={"b.png"})

    result = await tools(files)["ComposeVideo"].handler(
        project="Campana", scenes=[{"source_path": "a.png"}, {"source_path": "b.png"}], output_path="v.mp4"
    )

    assert "'b.png' cannot be read" in result and "Nothing was saved" in result
    assert files.written == {} and ffmpeg.calls == []


async def test_a_file_that_is_not_a_picture_is_a_message(ffmpeg):
    files = FakeFiles(data={"a.png": b"not an image"})

    result = await tools(files)["ComposeVideo"].handler(project="Campana", scenes=[{"source_path": "a.png"}], output_path="v.mp4")

    assert result.startswith("Could not join the scenes") and "'a.png' could not be read as a picture" in result
    assert files.written == {}


async def test_an_existing_video_is_not_replaced_unless_asked(ffmpeg):
    files = FakeFiles(existing={"Campana/v.mp4"})

    result = await tools(files)["ComposeVideo"].handler(project="Campana", scenes=[{"source_path": "a.png"}], output_path="v.mp4")

    assert "already exists" in result and files.written == {}


async def test_a_failed_ffmpeg_is_a_message_and_saves_nothing(ffmpeg):
    ffmpeg.code = 1
    files = FakeFiles()

    result = await tools(files)["ComposeVideo"].handler(project="Campana", scenes=[{"source_path": "a.png"}], output_path="v.mp4")

    assert "ffmpeg could not join the scenes: boom" in result and files.written == {}


def test_a_transparent_picture_goes_on_white():
    flat = Image.open(io.BytesIO(compose._picture(picture((0, 0, 0, 0), mode="RGBA"), "logo.png")))

    assert flat.mode == "RGB" and flat.getpixel((0, 0)) == (255, 255, 255)


def test_the_worker_has_the_tool_and_is_told_to_use_every_picture():
    from src.background import prompt

    assert "ComposeVideo" in background_config.TOOLS and "ComposeVideo" in video_tools.LOCAL_NAMES
    assert "every one of them must be in the result" in prompt.SYSTEM_PROMPT
    assert ComposeVideo.__name__ not in video_tools.NAMES
