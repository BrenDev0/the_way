"""The video tools against a stand-in for fal: sources uploaded to fal storage, the job
submitted to the queue, polled while it works, and the clip downloaded into the project."""

import json
from types import SimpleNamespace
from urllib.parse import unquote
from uuid import uuid4

import httpx
import pytest
from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import Credential, ToolContext
from src.background import config as background_config
from src.core.llm.domain import ToolCall
from src.core.tools.domain import ClientActionRequired, ClientRequest
from src.core.tools.gates import Allowance, AllowanceGate
from src.images import config as images_config
from src.video import config as video_config
from src.video import tools as video_tools

CLIP = b"\x00\x00\x00\x18ftypmp42 fake clip"


class FakeFiles:
    """Just what the video tools touch of ProjectFiles."""

    def __init__(self) -> None:
        self.stored = {("Campana", "fotos/gato.png"): (b"png-bytes", "image/png"),
                       ("Borradores", "adjuntos/WhatsApp Image 2026-10-22 at 16.23.24-cabaña.png"): (b"png", "image/png"),
                       ("Borradores", "clip.mp4"): (b"mp4-bytes", "video/mp4")}
        self.written: dict[str, tuple[bytes, str]] = {}

    async def project(self, name: str):
        if name not in {"Campana", "Borradores"}:
            raise LookupError(f"No project named '{name}'")
        return SimpleNamespace(name=name)

    async def source(self, project, path: str):
        if path.startswith("project:"):
            name, inner = path.removeprefix("project:").split("/", 1)
            return SimpleNamespace(name=name), inner
        return project, path

    async def read_bytes(self, project, path: str, limit: int):
        data, content_type = self.stored[(project.name, path)]
        return SimpleNamespace(name=path.rsplit("/", 1)[-1], content_type=content_type), data

    async def write(self, project, path: str, content: bytes, overwrite: bool = False, content_type=None):
        self.written[f"{project.name}/{path}"] = (content, content_type)
        return SimpleNamespace(size_bytes=len(content))


def context(files: FakeFiles, credentials: dict | None = None, should_stop=None) -> ToolContext:
    return ToolContext(
        should_stop=should_stop,
        files=files,  # type: ignore[arg-type]
        ports=make_tool_ports(),
        organization_id=uuid4(),
        user_id=uuid4(),
        user_role="member",
        bucket_store=FakeBucketStore(),
        credentials={"fal": Credential(secret="fal-test")} if credentials is None else credentials,
        llm_factory=None,  # type: ignore[arg-type]
    )


@pytest.fixture
def fal(monkeypatch):
    state = {"polls": 2, "submit_status": 200, "result": {"video": {"url": "https://cdn.fal/out.mp4"}}}
    seen: list[tuple[str, str, dict | None]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://v3.fal.media/files/upload":
            # the bytes go up with the CDN token, never the key
            assert request.headers["Authorization"] == "Bearer cdn-token"
            name = unquote(request.headers["X-Fal-File-Name"])
            seen.append((request.method, url, {"file_name": name, "bytes": len(request.content)}))
            return httpx.Response(200, json={"access_url": f"https://files.fal/{name}"})
        body = json.loads(request.content) if request.content and request.method == "POST" else None
        seen.append((request.method, url, body))
        if url == "https://rest.fal.ai/storage/auth/token?storage_type=fal-cdn-v3":
            assert request.headers["Authorization"] == "Key fal-test"
            return httpx.Response(200, json={
                "token": "cdn-token", "token_type": "Bearer",
                "base_url": "https://v3.fal.media", "expires_at": "2026-10-30T12:00:00+00:00",
            })
        if url == "https://cdn.fal/out.mp4":
            assert "Authorization" not in request.headers  # fal's key goes only to fal's API
            return httpx.Response(200, content=CLIP)
        assert request.headers["Authorization"] == "Key fal-test"
        if request.method == "POST":
            if state["submit_status"] != 200:
                return httpx.Response(state["submit_status"], json={"detail": "nope"})
            return httpx.Response(200, json={
                "request_id": "r1",
                "status_url": "https://queue.fal.run/x/requests/r1/status",
                "response_url": "https://queue.fal.run/x/requests/r1",
            })
        if request.method == "PUT" and url.endswith("/cancel"):
            if state.get("cancel_status", 200) != 200:
                return httpx.Response(state["cancel_status"], json={"detail": "ALREADY_IN_PROGRESS"})
            return httpx.Response(200, json={"status": "CANCELLATION_REQUESTED"})
        if url.endswith("/status"):
            if state["polls"]:
                state["polls"] -= 1
                return httpx.Response(202, json={"status": "IN_PROGRESS"})
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(200, json=state["result"])

    real = httpx.AsyncClient
    monkeypatch.setattr(
        video_tools.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handle), **kwargs)
    )
    monkeypatch.setattr(video_config, "POLL_SECONDS", 0)
    return SimpleNamespace(seen=seen, state=state)


async def test_a_video_from_text_is_submitted_polled_and_saved_as_mp4(fal):
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    result = await generate(
        project="Campana", prompt="un gato en la playa", output_path="teaser",
        seconds=40, aspect_ratio="9:16", model="kling-4",
    )

    submit = fal.seen[0]
    assert submit[1] == "https://queue.fal.run/kling/v4/text-to-video"
    # clamped to what Kling 4 makes, and as the integer it takes
    assert submit[2] == {"prompt": "un gato en la playa", "duration": 30, "aspect_ratio": "9:16"}
    assert [url for _, url, _ in fal.seen].count("https://queue.fal.run/x/requests/r1/status") == 3
    assert files.written == {"Campana/teaser.mp4": (CLIP, "video/mp4")}
    assert "Kling 4.0 (kling-4)" in result and "Campana/teaser.mp4" in result


async def test_each_model_gets_its_own_inputs(fal):
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    await generate(project="Campana", prompt="p", output_path="a.mp4", seconds=8, aspect_ratio="21:9", model="kling-3")

    # Kling 3 takes the length as a string, and has no 21:9
    assert fal.seen[0][1] == "https://queue.fal.run/fal-ai/kling-video/v3/pro/text-to-video"
    assert fal.seen[0][2] == {"prompt": "p", "duration": "8"}


async def test_an_image_from_another_project_is_uploaded_and_animated(fal):
    files = FakeFiles()
    animate = video_tools.build(context(files))["AnimateImage"].handler

    await animate(
        project="Borradores", image_path="project:Campana/fotos/gato.png",
        prompt="el gato salta", output_path="gato.mp4", model="seedance-2.5",
    )

    submit = next(entry for entry in fal.seen if entry[1].startswith("https://queue.fal.run/bytedance"))
    assert submit[1] == "https://queue.fal.run/bytedance/seedance-2.5/image-to-video"
    assert submit[2] == {"prompt": "el gato salta", "image_url": "https://files.fal/gato.png"}
    assert "Borradores/gato.mp4" in files.written


async def test_a_png_with_spaces_and_accents_in_its_name_goes_up(fal):
    files = FakeFiles()
    animate = video_tools.build(context(files))["AnimateImage"].handler

    result = await animate(
        project="Borradores", image_path="adjuntos/WhatsApp Image 2026-10-22 at 16.23.24-cabaña.png",
        prompt="la cámara se acerca a la cabaña", output_path="cabana.mp4", model="kling-3",
    )

    uploaded = next(body for _, url, body in fal.seen if url == "https://v3.fal.media/files/upload")
    assert uploaded["file_name"] == "WhatsApp Image 2026-10-22 at 16.23.24-cabaña.png"
    submit = next(body for _, url, body in fal.seen if url.endswith("/v3/pro/image-to-video"))
    assert submit["start_image_url"] == "https://files.fal/WhatsApp Image 2026-10-22 at 16.23.24-cabaña.png"
    assert "Borradores/cabana.mp4" in result


async def test_a_clip_is_edited_with_kling_omni(fal):
    files = FakeFiles()
    edit = video_tools.build(context(files))["EditVideo"].handler

    await edit(
        project="Borradores", video_path="clip.mp4", prompt="@Video1 de noche",
        output_path="clip-noche.mp4", model="kling-omni",
    )

    submit = next(entry for entry in fal.seen if entry[1].startswith("https://queue.fal.run/fal-ai"))
    assert submit[1] == "https://queue.fal.run/fal-ai/kling-video/o3/standard/video-to-video/edit"
    assert submit[2] == {"prompt": "@Video1 de noche", "video_url": "https://files.fal/clip.mp4"}


async def test_a_refusal_comes_back_as_text_the_model_can_act_on(fal):
    fal.state["submit_status"] = 422
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    result = await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert result == "Making the video failed: fal refused the request: nope"
    assert files.written == {}


async def test_each_video_logs_how_long_it_waited_and_how_long_it_took(fal, caplog):
    fal.state["polls"] = 2
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    with caplog.at_level("INFO", logger="src.video.tools"):
        await generate(project="Campana", prompt="p", output_path="a.mp4", seconds=9, model="seedance-2.5")

    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Video made")]
    assert "seconds=9" in line and "queued=" in line and "generating=" in line and "total=" in line


async def test_the_default_wait_is_long_enough_for_a_longer_clip():
    # measured: 9 seconds takes 9 to 11 minutes
    assert video_config.TIMEOUT_SECONDS >= 30 * 60


async def test_a_job_that_runs_too_long_is_abandoned(fal, monkeypatch, caplog):
    fal.state["polls"] = 10
    monkeypatch.setattr(video_config, "TIMEOUT_SECONDS", 0)
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    with caplog.at_level("WARNING", logger="src.video.tools"):
        result = await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert "abandoned" in result and files.written == {}
    assert "Video abandoned after" in caplog.text


def test_without_a_fal_key_there_are_no_video_tools():
    from src.assistants.catalog import unavailable

    without = context(FakeFiles(), credentials={})
    assert not video_tools.available(without)
    assert any("video generation" in line for line in unavailable(without))


def test_video_tools_always_ask_offer_only_fitting_models_and_reach_background_workers():
    built = video_tools.build(context(FakeFiles()))

    assert all(tool.always_ask for tool in built.values())
    assert built["EditVideo"].choices == {"model": ("kling-4", "kling-omni")}
    assert "kling-omni" not in built["GenerateVideo"].choices["model"]
    assert {"GenerateVideo", "AnimateImage", "EditVideo"} <= background_config.TOOLS


async def test_an_image_approval_never_lets_a_video_through():
    gate = AllowanceGate(
        frozenset({"GenerateImages", "GenerateVideo"}),
        Allowance(remaining=10, args={"model": images_config.SUNBURST}),
        lambda request: images_config.images_in(request.call.name, request.call.args),
        covers=images_config.TOOLS,
    )
    image = ClientRequest(call=ToolCall(id="i", name="GenerateImages", args={"images": [{}]}), requires_approval=True)
    video = ClientRequest(call=ToolCall(id="v", name="GenerateVideo", args={}), requires_approval=True)

    assert (await gate.decide([image]))[0].approved
    with pytest.raises(ClientActionRequired) as stopped:
        await gate.decide([video])
    assert [r.call.id for r in stopped.value.requests] == ["v"]


# --- a job we stop waiting for is cancelled on fal's side ---------------------------------------


async def test_an_abandoned_job_is_cancelled_on_fal(fal, monkeypatch):
    fal.state["polls"] = 10
    monkeypatch.setattr(video_config, "TIMEOUT_SECONDS", 0)
    generate = video_tools.build(context(FakeFiles()))["GenerateVideo"].handler

    await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert ("PUT", "https://queue.fal.run/x/requests/r1/cancel") in [(m, u) for m, u, _ in fal.seen]


async def test_a_finished_job_is_not_cancelled(fal):
    generate = video_tools.build(context(FakeFiles()))["GenerateVideo"].handler

    await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert not [seen for seen in fal.seen if seen[0] == "PUT"]


async def test_fal_refusing_to_cancel_changes_nothing(fal, monkeypatch, caplog):
    """A job already being made cannot be cancelled: the clip is still reported as abandoned."""
    fal.state["polls"] = 10
    fal.state["cancel_status"] = 400
    monkeypatch.setattr(video_config, "TIMEOUT_SECONDS", 0)
    files = FakeFiles()
    generate = video_tools.build(context(files))["GenerateVideo"].handler

    with caplog.at_level("INFO", logger="src.video.tools"):
        result = await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert "abandoned" in result and files.written == {}
    assert "did not cancel" in caplog.text


# --- the user presses Stop while a video is being made ---------------------------------------------


async def test_stop_ends_the_wait_at_once_and_cancels_the_job_on_fal(fal):
    fal.state["polls"] = 100
    asked = []

    async def should_stop():
        asked.append(1)
        return len(asked) >= 2  # pressed during the second look at the job

    files = FakeFiles()
    generate = video_tools.build(context(files, should_stop=should_stop))["GenerateVideo"].handler

    result = await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert result == video_tools.STOPPED
    assert files.written == {}
    assert ("PUT", "https://queue.fal.run/x/requests/r1/cancel") in [(m, u) for m, u, _ in fal.seen]
    assert len(asked) == 2  # it did not carry on polling


async def test_a_video_that_is_already_made_is_kept_when_stop_comes_after_it_finished(fal):
    fal.state["polls"] = 0  # fal says COMPLETED at the first look

    async def should_stop():
        return True

    files = FakeFiles()
    generate = video_tools.build(context(files, should_stop=should_stop))["GenerateVideo"].handler

    result = await generate(project="Campana", prompt="p", output_path="a.mp4")

    assert result.startswith("Made with") and len(files.written) == 1


async def test_a_run_nobody_can_stop_waits_as_before(fal):
    generate = video_tools.build(context(FakeFiles()))["GenerateVideo"].handler

    assert (await generate(project="Campana", prompt="p", output_path="a.mp4")).startswith("Made with")


def test_the_stopped_message_tells_the_agent_not_to_start_over():
    assert "Do not ask" in video_tools.STOPPED


def png(width: int, height: int) -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def frames(monkeypatch):
    """The frames of a made clip, as if ffmpeg had taken them from a clip of the given size."""
    from src.video import overlay

    size = {"width": 1080, "height": 1920}

    async def sheet(data):
        return png(30, 20), overlay.VideoInfo(size["width"], size["height"], 15.0, True)

    monkeypatch.setattr(overlay, "frame_sheet", sheet)
    return size


async def test_a_made_clip_comes_back_with_its_frames_and_what_to_check_in_them(fal, frames):
    generate = video_tools.build(context(FakeFiles()))["GenerateVideo"].handler

    result = await generate(project="Campana", prompt="p", output_path="a.mp4", aspect_ratio="9:16")

    assert result.text.startswith("Made with") and "1080x1920 (vertical)" in result.text
    assert "on their side" in result.text and "no letters" in result.text and "INCOMPLETE" in result.text
    assert len(result.images) == 1 and result.images[0].mime_type == "image/jpeg"
    assert "WAS ASKED FOR" not in result.text


async def test_a_clip_of_the_wrong_shape_is_called_out(fal, frames):
    frames.update(width=1920, height=1080)
    generate = video_tools.build(context(FakeFiles()))["GenerateVideo"].handler

    result = await generate(project="Campana", prompt="p", output_path="a.mp4", aspect_ratio="9:16")

    assert "IT IS HORIZONTAL BUT 9:16 (vertical) WAS ASKED FOR" in result.text


async def test_frames_that_cannot_be_taken_never_cost_the_clip(fal, monkeypatch):
    from src.video import overlay

    async def broken(data):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(overlay, "frame_sheet", broken)
    files = FakeFiles()

    result = await video_tools.build(context(files))["GenerateVideo"].handler(project="Campana", prompt="p", output_path="a.mp4")

    assert result.startswith("Made with") and "No frames could be taken" in result and len(files.written) == 1


async def test_a_start_image_of_the_wrong_shape_is_refused_before_fal_is_paid(fal):
    files = FakeFiles()
    files.stored[("Campana", "fotos/estudio.png")] = (png(1536, 1024), "image/png")
    animate = video_tools.build(context(files))["AnimateImage"].handler

    result = await animate(
        project="Campana", image_path="fotos/estudio.png", prompt="p", output_path="a.mp4", aspect_ratio="9:16"
    )

    assert result.startswith("Nothing was made or paid for") and "1536x1024 (horizontal)" in result
    assert "crop_aspect '9:16'" in result and "Do not rotate" in result
    assert fal.seen == [] and files.written == {}


async def test_a_start_image_of_the_right_shape_is_animated(fal, frames):
    files = FakeFiles()
    files.stored[("Campana", "fotos/estudio.png")] = (png(1024, 1536), "image/png")
    animate = video_tools.build(context(files))["AnimateImage"].handler

    result = await animate(
        project="Campana", image_path="fotos/estudio.png", prompt="p", output_path="a.mp4", aspect_ratio="9:16"
    )

    assert result.text.startswith("Made with") and len(files.written) == 1


def test_rotating_a_picture_is_not_the_way_to_change_its_shape():
    from src.media.tool_schemas import TransformImage
    from src.video.tool_schemas import AnimateImage

    assert "never to turn a horizontal picture into a vertical one" in TransformImage.model_fields["rotate"].description
    assert "NEVER rotate" in (AnimateImage.__doc__ or "")


@pytest.fixture
def voiced(monkeypatch):
    """The clip's voice taken off and put back, as if ffmpeg had done it, on a clip of the given size."""
    from src.video import overlay, sound

    clip = {"width": 1080, "height": 1920, "seconds": 9.0, "audio": True}
    restored: list[tuple[bytes, bytes]] = []

    async def voice_track(data):
        if not clip["audio"]:
            raise sound.SoundError("the clip has no sound to move the lips to. Lay the exact words on it first with AddVoiceoverToVideo")
        return b"wav", overlay.VideoInfo(clip["width"], clip["height"], clip["seconds"], True)

    async def restore_track(synced, original):
        restored.append((synced, original))
        return b"synced-with-our-voice"

    monkeypatch.setattr(sound, "voice_track", voice_track)
    monkeypatch.setattr(sound, "restore_track", restore_track)
    return SimpleNamespace(clip=clip, restored=restored)


async def test_lip_sync_sends_the_clip_and_its_voice_and_keeps_the_voice_exactly(fal, frames, voiced):
    files = FakeFiles()
    lip_sync = video_tools.build(context(files))["LipSyncVideo"].handler

    result = await lip_sync(project="Borradores", video_path="clip.mp4", output_path="final.mp4")

    submitted = [(url, body) for method, url, body in fal.seen if method == "POST" and url.startswith("https://queue.fal.run/")]
    assert submitted == [("https://queue.fal.run/veed/lipsync/v2", {
        "video_url": "https://files.fal/clip.mp4", "audio_url": "https://files.fal/voice.wav",
    })]
    assert voiced.restored == [(CLIP, b"mp4-bytes")]
    assert files.written["Borradores/final.mp4"][0] == b"synced-with-our-voice"
    assert result.text.startswith("Lips matched with VEED Lipsync 2") and "mouth is open" in result.text


async def test_lip_sync_on_a_clip_with_no_voice_is_refused_before_fal_is_paid(fal, voiced):
    voiced.clip["audio"] = False
    files = FakeFiles()

    result = await video_tools.build(context(files))["LipSyncVideo"].handler(
        project="Borradores", video_path="clip.mp4", output_path="final.mp4"
    )

    assert result.startswith("Nothing was made or paid for") and "AddVoiceoverToVideo" in result
    assert fal.seen == [] and files.written == {}


async def test_a_clip_the_cheap_model_cannot_take_names_the_models_that_can(fal, voiced):
    voiced.clip["seconds"] = 15.0
    files = FakeFiles()

    result = await video_tools.build(context(files))["LipSyncVideo"].handler(
        project="Borradores", video_path="clip.mp4", output_path="final.mp4", model="kling-lipsync"
    )

    assert "Kling LipSync takes clips of 2-10 s and this one is 15.0 s" in result
    assert "veed-lipsync-2 or sync-3" in result
    assert fal.seen == [] and files.written == {}


def test_lip_sync_asks_every_time_lets_the_user_pick_and_stays_out_of_the_chat():
    tool = video_tools.build(context(FakeFiles()))["LipSyncVideo"]

    assert tool.requires_approval and tool.always_ask
    assert tool.choices == {"model": ("veed-lipsync-2", "sync-3", "kling-lipsync")}
    assert "$8 a minute" in tool.preview(project="Borradores", video_path="clip.mp4", output_path="final.mp4")
    assert "LipSyncVideo" in video_tools.NAMES and "LipSyncVideo" in background_config.TOOLS
