"""Video generation and editing on fal (Seedance, Kling), saved into the user's projects.

Every call is approved by the user -- in a background task too, which suspends until they
answer (Tool.always_ask) -- and whoever approves picks the model (Tool.choices). Unlike
images, one approval never covers the next video. The calls run on the organization's fal
key, as jobs on fal's queue: submitted, polled until done, then downloaded.
"""

import asyncio
import base64
import io
import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import httpx
from openai import AsyncOpenAI
from PIL import Image

from src.api_keys.domain import Provider
from src.assistants.context import ToolContext
from src.core.exceptions import NotFoundError, ValidationError
from src.core.tools.domain import Tool, ToolImage, ToolOutput
from src.motion.schemas import VideoRequest
from src.motion_client import client as motion_client
from src.motion_client.client import MotionFailed, MotionUnavailable
from src.projects import html_images
from src.projects.domain import ProjectFile

from . import (
    captions as captions_module,
)
from . import (
    compose,
    config,
    motion_plan,
    music,
    overlay,
    reframe,
    scene_plan,
    sketches,
    sound,
    speech,
    storyboard,
    themes,
)
from .tool_schemas import (
    AddLogoToVideo,
    AddMusicToVideo,
    AddSubtitlesToVideo,
    AddTextToVideo,
    AddVoiceoverToVideo,
    AnimateImage,
    ComposeVideo,
    CreateStoryboard,
    DrawStoryboard,
    EditVideo,
    GenerateVideo,
    LipSyncVideo,
    ReadVideoTheme,
    ReframeVideo,
    RemoveVideoAudio,
    RenderCodeVideo,
)

logger = logging.getLogger(__name__)

# The tools that make a video. They are only ever used inside a background task (a clip takes
# minutes, and a chat turn should not): the conversation is not given them.
NAMES = (GenerateVideo.__name__, AnimateImage.__name__, EditVideo.__name__, LipSyncVideo.__name__)
LOCAL_NAMES = (
    AddTextToVideo.__name__, AddLogoToVideo.__name__, RemoveVideoAudio.__name__, AddVoiceoverToVideo.__name__,
    ComposeVideo.__name__, RenderCodeVideo.__name__, ReadVideoTheme.__name__,
    DrawStoryboard.__name__, CreateStoryboard.__name__, AddMusicToVideo.__name__,
    AddSubtitlesToVideo.__name__, ReframeVideo.__name__,
)

NO_KEY = (
    "Video generation needs a fal key, and none has been set up for this organization. "
    "Tell them Xplorers sets keys up for their organization; do not try again."
)


NO_OPENAI_KEY = (
    "A voiceover needs an OpenAI key, and none has been set up for this organization. "
    "Tell them Xplorers sets keys up for their organization; do not try again."
)

MOTION_FAILED = (
    "The video service had a problem of its own while rendering -- not a fault in the scene's code, so do "
    "not change the code for it. Try the same call once more. If it fails again, stop and tell the user in "
    "plain words that the video service had a problem and to try again later -- never an error name or code."
)
NO_MOTION = (
    "Videos made from code need the motion service, and it is not set up or not answering. "
    "Tell the user to contact Xplorers; do not try again."
)

STOPPED = (
    "The user stopped the work while this video was being made, so it was cancelled and nothing "
    "was saved (a job fal was already making may still finish and be billed there). Do not ask "
    "for it again unless the user says to."
)


class FalError(Exception):
    pass


def available(context: ToolContext) -> bool:
    return str(Provider.FAL) in context.credentials


def motion_available(motion: Any = None) -> bool:
    return not isinstance(motion or motion_client.from_settings(), motion_client.UnavailableMotion)


def voiceover_available(context: ToolContext) -> bool:
    return str(Provider.OPENAI) in context.credentials


def _option(value: Any, allowed: tuple[str, ...], fallback: str) -> str:
    return value if value in allowed else fallback


def _mp4(path: str) -> str:
    path = str(path).strip().strip("/")
    return path if path.lower().endswith(".mp4") else f"{PurePosixPath(path).with_suffix('')}.mp4"


def _moved(asked: list[float], voiced: sound.Voiced) -> str:
    """Lines that started later than asked because the one before was still being said."""
    moved = [
        f"line {number} starts at {real:.1f}s instead of {wanted:g}s"
        for number, (wanted, real) in enumerate(zip(sorted(asked), voiced.starts, strict=False), start=1)
        if real - wanted > 0.05
    ]
    return ". Placed one after another: " + "; ".join(moved) if moved else ""


def _pauses(starts: list[float], voiced: sound.Voiced) -> str:
    """What to tell the agent when the voice leaves dead air: it cannot hear the result, and
    a sentence split across lines with a long wait between them sounds broken."""
    notes = []
    for number, (end, start) in enumerate(zip(voiced.ends, starts[1:], strict=False), start=1):
        if start - end > config.VOICEOVER_MAX_GAP_SECONDS:
            notes.append(f"{start - end:.1f}s of silence between line {number} and line {number + 1}")
    if voiced.seconds - max(voiced.ends) > config.VOICEOVER_MAX_TAIL_SECONDS:
        notes.append(f"{voiced.seconds - max(voiced.ends):.1f}s of silence at the end")
    if not notes:
        return ""
    return (
        ". Heads up: " + "; ".join(notes) + ". Unless the user wants the pauses, redo it with the "
        "sentence as one line, or start the lines closer together (overwrite=true)"
    )


def _seconds(model: config.VideoModel, seconds: Any) -> dict[str, Any]:
    if not isinstance(seconds, int):
        return {}
    clamped = min(max(seconds, model.min_seconds), model.max_seconds)
    return {"duration": clamped if model.seconds_as_int else str(clamped)}



def _shape_of(width: int, height: int) -> str:
    if abs(width - height) <= max(width, height) * 0.05:
        return "square"
    return "vertical" if height > width else "horizontal"


SHAPES = {"9:16": "vertical", "3:4": "vertical", "1:1": "square", "16:9": "horizontal", "21:9": "horizontal", "4:3": "horizontal"}


def _wrong_shape(picture: bytes, aspect_ratio: str) -> str | None:
    """The refusal for a start image whose shape is not the clip's, or None when it fits."""
    wanted = SHAPES.get(aspect_ratio)
    try:
        width, height = Image.open(io.BytesIO(picture)).size
    except (OSError, ValueError):
        return None  # not ours to judge; fal says if it cannot read it
    got = _shape_of(width, height)
    if wanted is None or wanted == got:
        return None
    return (
        f"Nothing was made or paid for: the image is {width}x{height} ({got}) but the clip must be "
        f"{aspect_ratio} ({wanted}), and the image sets the clip's frame. Make the image again at that "
        f"shape, or crop it with TransformImage crop_aspect '{aspect_ratio}', then call again. Do not "
        "rotate it: that lays the picture on its side."
    )


def _checklist(info: overlay.VideoInfo, shape: str | None) -> str:
    """What the agent must see in the frames before the clip is used: the faults a video model
    makes that only show in the picture."""
    got = _shape_of(info.width, info.height)
    wanted = SHAPES.get(shape or "")
    mismatch = (
        f" IT IS {got.upper()} BUT {shape} ({wanted}) WAS ASKED FOR: do not use it."
        if wanted and wanted != got else ""
    )
    return (
        f"The file is {info.width}x{info.height} ({got}), {info.seconds:.1f}s.{mismatch} Frames from "
        "its start, middle and end are attached. Look at them before you use the clip: "
        "(1) the people and the room stand upright -- not on their side, not upside down; "
        "(2) no letters, words, signs, logos or screens with writing anywhere in the picture "
        "(a video model cannot spell, so any it drew are garbled); "
        "(3) the framing is the shape the task asks for. If any of these fails, the clip must not "
        "be delivered: make it again with the cause fixed (a start image of the right shape, "
        "never a rotated one; 'no text, no letters, no logos' in the prompt) -- the user approves "
        "each new clip -- or report the task INCOMPLETE and say what was wrong."
    )


SCENE_CHECKLIST = (
    "One frame per second is attached, each captioned with its second and the storyboard shot it "
    "belongs to. Check EVERY frame against that shot of the approved storyboard before you use the video: "
    "(1) what the shot says is seen IS seen -- the place, each character, what they do (a person who must "
    "walk is visible and walking, a door they must go through is gone through), and nothing else stands in "
    "for it; (2) the camera does what the shot says; (3) the picture is not empty, black or mostly sky or "
    "floor, the subject is in view and not cut off by the edges; (4) every word is on the surface the "
    "storyboard puts it on (a sign, a window), spelled exactly, readable at that size, and not floating in "
    "the air unless the storyboard asks for a title. Write down, shot by shot, what you see against what "
    "the storyboard says. If any shot fails, fix the code and make it again (say in the summary what you "
    "fixed -- the user approves each new video), or report the task INCOMPLETE and say what was wrong."
)

NO_STORYBOARD = (
    "there is no approved storyboard at '{path}' in {project} ({why}). Every video starts with a "
    "storyboard: call CreateStoryboard with the shots, the user approves it, then make the video with "
    "storyboard_path set to the path it saved."
)


async def approved_storyboard(files: Any, project: str, path: str) -> dict[str, Any] | str:
    """The storyboard the user approved for this video, or what to tell the agent instead."""
    if not path:
        return NO_STORYBOARD.format(path="", project=project, why="no storyboard_path was given")
    try:
        target = await files.project(project)
        source, inner = await files.source(target, path)
        _, data = await files.read_bytes(source, inner, limit=1024 * 1024)
    except (NotFoundError, ValidationError) as exc:
        return NO_STORYBOARD.format(path=path, project=project, why=getattr(exc, "message", str(exc)))
    board = storyboard.read(data)
    if isinstance(board, str):
        return NO_STORYBOARD.format(path=path, project=project, why=board)
    return board


def _per_second(seconds: float) -> list[float]:
    """One moment in each second of a clip, at most 12, so every shot is seen."""
    count = max(1, min(12, int(round(seconds))))
    return [seconds * (index + 0.5) / count for index in range(count)]


STORYBOARD_PICTURES_CHECKLIST = (
    "Look at every picture against its shot before anyone sees it: is it what that shot says, from that "
    "camera, the right shape, the person or product where they should be, the words on screen spelled exactly "
    "and placed where the shot says, nothing cut off at the edges? If a picture is wrong, fix the scene or the "
    "prompt and draw again; the user approves the storyboard looking at these pictures."
)


async def _scene_pictures(
    motion: Any, html: str, theme: str | None, aspect_ratio: str,
    spans: list[tuple[float, float]], labels: list[str], columns: int,
) -> bytes:
    """A code video's storyboard: the scene itself at the middle of each shot."""
    width, height = _scene_size(aspect_ratio, "480p")
    moments = [(start + end) / 2 for start, end in spans]
    fps = 12
    request = VideoRequest(
        html=html, width=width, height=height, fps=fps, seconds=spans[-1][1], theme=theme, times=moments
    )
    made = await motion.video(request)
    info = await overlay.probe_bytes(made)
    # a motion service that knows `times` sends one frame per moment; an older one, the whole clip
    stills = info.seconds <= (len(moments) + 1) / fps
    # a seek returns the first frame at or after it: halfway between two stills lands on the second
    picks = [max(0.0, (index - 0.5) / fps) for index in range(len(moments))] if stills else moments
    named = dict(zip(picks, labels, strict=True))
    sheet, _ = await overlay.frame_sheet(
        made, height=480, moments=lambda _seconds: picks, label=lambda second: named[second], columns=columns
    )
    return sheet


def _sound_still_to_add(board: dict[str, Any] | None) -> str:
    """The sound the approved storyboard asks for: a rendered scene is silent, and the task is not
    done until it is on."""
    steps = []
    if board and board.get("voiceover"):
        steps.append("the voiceover with AddVoiceoverToVideo")
    if board and board.get("music"):
        steps.append(f"then the music '{board['music']}' with AddMusicToVideo (prompt in English)")
    if not steps:
        return ""
    return " Once the picture is right, the storyboard still asks for " + ", ".join(steps) + ": the task is not finished without it."


async def look_scene(made: bytes, said: str, board: dict[str, Any] | None) -> str | ToolOutput:
    """A code video's report with a frame per second, each labelled with its storyboard shot."""
    def label(second: float) -> str:
        return f"{second:.1f}s · toma {storyboard.at_second(board, second)}" if board else f"{second:.1f}s"

    try:
        sheet, _info = await overlay.frame_sheet(made, height=360, moments=_per_second, label=label, columns=5)
    except Exception as exc:  # noqa: BLE001 -- the video is saved; the frames are a check on it
        logger.warning("No frames could be taken from a scene video: %s", exc)
        return f"{said}. No frames could be taken to check it ({exc}); say so in the report."
    return ToolOutput(
        text=f"{said}. {SCENE_CHECKLIST}{_sound_still_to_add(board)}",
        images=(ToolImage(base64.b64encode(sheet).decode("ascii"), "image/jpeg"),),
    )


async def look(made: bytes, said: str, shape: str | None, checklist: str | None = None) -> str | ToolOutput:
    """The saved clip's report, with frames of it for the agent to check before it goes on."""
    try:
        sheet, info = await overlay.frame_sheet(made)
    except Exception as exc:  # noqa: BLE001 -- the clip is saved and paid for; the frames are a check on it
        logger.warning("No frames could be taken from a made clip: %s", exc)
        return f"{said}. No frames could be taken to check it ({exc}); say so in the report."
    return ToolOutput(
        text=f"{said}. {checklist or _checklist(info, shape)}",
        images=(ToolImage(base64.b64encode(sheet).decode("ascii"), "image/jpeg"),),
    )


# Words laid over the canvas as a page element look pasted on: no light, no perspective, never
# hidden by what passes in front. They belong in the scene, on the things that carry them.
_HTML_TEXT = re.compile(r"<(h[1-6]|p|span|div|label)\b[^>]*>\s*[^<\s][^<]*</\1>", re.IGNORECASE)
_SCRIPT_TEXT = re.compile(r"\.(textContent|innerText|innerHTML)\s*=(?!=)(?!\s*(?:''|\"\"|``))")


def _scene_page(
    html: str | None, plan: Any, theme: str | None, seconds: float, spans: list[tuple[float, float]] | None,
    pictures: dict[str, str] | None = None,
) -> str:
    """The page to render: the html given, or the page that plays the plan. Raises ValueError with
    what to fix."""
    if plan is not None and (html or "").strip():
        raise ValueError("give a plan or html, not both")
    if plan is None:
        if not (html or "").strip():
            raise ValueError("give the scene: a plan (see ReadVideoTheme) or html")
        return str(html)
    if not theme:
        raise ValueError("a plan is played by a theme: pass theme (blocks, anime, neon or brand)")
    if theme == "brand":
        if wrong := motion_plan.problems(plan, float(seconds), spans):
            raise ValueError(wrong)
        return motion_plan.page(plan, float(seconds), pictures)
    if wrong := scene_plan.problems(plan, float(seconds), spans):
        raise ValueError(wrong)
    return scene_plan.page(plan, float(seconds))


def _rubric(plan: Any, theme: str | None) -> str:
    if plan is None:
        return ""
    return motion_plan.RUBRIC if theme == "brand" else scene_plan.RUBRIC


def _spans(board: Any) -> list[tuple[float, float]] | None:
    if not isinstance(board, dict) or not board.get("shots"):
        return None
    return [(float(s["start_seconds"]), float(s["end_seconds"])) for s in board["shots"]]


def _overlaid_text(html: str) -> str | None:
    body = re.sub(r"<script\b.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)
    if _HTML_TEXT.search(body) or _SCRIPT_TEXT.search(html):
        return (
            "the page lays text over the canvas as HTML elements. Words are drawn INTO the scene: with a "
            "theme, signText() on a sign, window or screen (or textMesh for a title card the storyboard "
            "asks for). Remove the HTML text and call again."
        )
    return None


def _label(model: str) -> str:
    return f"{config.MODELS_BY_KEY[model].label} ({model})"


def _describe_generate(project: str, output_path: str, model: str = config.DEFAULT_MODEL, **_: Any) -> str:
    return f"generar un video {storyboard.at(project, _mp4(output_path))}"


def _following(storyboard_path: str = "", shots: list[int] | None = None, **_: Any) -> str:
    if not storyboard_path:
        return ""
    taken = f", tomas {', '.join(str(s) for s in shots)}" if shots else ""
    return f"\nSigue el guion aprobado: {storyboard_path}{taken}"


def _preview_generate(
    project: str, prompt: str, output_path: str, seconds: int | None = None,
    aspect_ratio: str = "16:9", **rest: Any,
) -> str:
    length = f"{seconds} s" if seconds else "duración por defecto"
    return f"{_mp4(output_path)} -- {length}, {aspect_ratio}{_following(**rest)}\n\n{prompt}"


SCENE_SIZES = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1)}
# 480p only for storyboard pictures: quick to draw, plenty to judge a shot by
SCENE_SHORT_SIDE = {"480p": 480, "720p": 720, "1080p": 1080}


def _scene_size(aspect_ratio: str, resolution: str) -> tuple[int, int]:
    across, down = SCENE_SIZES.get(aspect_ratio, (16, 9))
    short = SCENE_SHORT_SIDE.get(resolution, 720)
    scale = short / min(across, down)
    # H.264 takes only even sides: 9:16 at 480p is 480x853.3, which must be 480x854
    return 2 * round(across * scale / 2), 2 * round(down * scale / 2)


def _describe_scene(project: str, output_path: str, **_: Any) -> str:
    return f"generar un video con código {storyboard.at(project, _mp4(output_path))}"


UNCHANGED_PICTURES = (
    "THESE PICTURES ARE IDENTICAL TO THE PREVIOUS VERSION: nothing you changed shows on screen. If the user asked for "
    "something to look different, the plan did not carry it -- find the field that does (ReadVideoTheme lists them) and "
    "change the plan, or tell the user plainly that this cannot be changed yet and what can. Never write the change only "
    "in the script's text, and never report as done a change that is not in the pictures. "
)

THEME_LABELS = {"blocks": "Bloques", "anime": "Anime", "neon": "Neón retro", "brand": "Redes sociales"}


def _preview_scene(
    output_path: str, summary: str, seconds: float, aspect_ratio: str = "16:9",
    resolution: str = "720p", fps: int = 30, theme: str | None = None, **_: Any,
) -> str:
    styled = f", tema {THEME_LABELS.get(theme or "", theme)}" if theme else ""
    return (
        f"{_mp4(output_path)} -- {seconds:g} s, {aspect_ratio}, {resolution}, {fps} fps{styled}, sin sonido "
        f"(la música y la voz van después){_following(**_)}\n\n{summary}"
    )


def _describe_animate(project: str, image_path: str, output_path: str, **_: Any) -> str:
    return f"animar {storyboard.shown(project, image_path)} en un video {storyboard.at(project, _mp4(output_path))}"


def _preview_animate(
    project: str, image_path: str, prompt: str, output_path: str,
    end_image_path: str | None = None, seconds: int | None = None, **rest: Any,
) -> str:
    frames = f"Desde: {image_path}" + (f"\nTermina en: {end_image_path}" if end_image_path else "")
    length = f"{seconds} s" if seconds else "duración por defecto"
    return f"{frames}\nHasta: {_mp4(output_path)} -- {length}{_following(**rest)}\n\n{prompt}"


def _describe_edit(project: str, video_path: str, output_path: str, **_: Any) -> str:
    return f"editar el video {storyboard.shown(project, video_path)} {storyboard.at(project, _mp4(output_path))}"


def _describe_lip_sync(project: str, video_path: str, output_path: str, **_: Any) -> str:
    return f"sincronizar los labios de {storyboard.shown(project, video_path)} con su voz {storyboard.at(project, _mp4(output_path))}"


def _preview_lip_sync(project: str, video_path: str, output_path: str, **_: Any) -> str:
    prices = "\n".join(f"- {key}: {model.label}, {model.price}" for key, model in config.LIPSYNC_BY_KEY.items())
    return (
        f"Desde: {video_path}\nHasta: {_mp4(output_path)}\n\nLos labios de la persona se mueven al ritmo de la voz "
        f"que ya tiene el clip; la voz se queda exactamente como está.\n\nModelos:\n{prices}"
    )


def _too_far(model: config.LipSyncModel, info: overlay.VideoInfo) -> str | None:
    """Why a clip is outside what the model takes, or None. Said before anything is paid for."""
    if info.seconds < model.min_seconds or (model.max_seconds and info.seconds > model.max_seconds):
        top = f"-{model.max_seconds:g}" if model.max_seconds else "+"
        return f"{model.label} takes clips of {model.min_seconds:g}{top} s and this one is {info.seconds:.1f} s"
    sides = (info.width, info.height)
    if (model.min_side and min(sides) < model.min_side) or (model.max_side and max(sides) > model.max_side):
        return f"{model.label} takes sides of {model.min_side}-{model.max_side} px and this clip is {info.width}x{info.height}"
    return None


def _preview_edit(
    project: str, video_path: str, prompt: str, output_path: str,
    reference_image_paths: list[str] | None = None, **_: Any,
) -> str:
    references = f"\nReferencias: {', '.join(reference_image_paths)}" if reference_image_paths else ""
    return f"Desde: {video_path}{references}\nHasta: {_mp4(output_path)}\n\n{prompt}"


def _describe_music(project: str, video_path: str, **_: Any) -> str:
    return f"poner música de fondo en {storyboard.shown(project, video_path)}" + ("" if project == storyboard.WORKSPACE_PROJECT else f" en {project}")


def _preview_music(
    video_path: str, prompt: str | None = None, music_path: str | None = None,
    volume: float = 0.35, **_: Any,
) -> str:
    source = (
        f"Archivo de música: {music_path}" if music_path
        else f"Música hecha a medida (instrumental, unos US$0,03):\n{prompt}"
    )
    return (
        f"Sobre: {video_path}\n{source}\n\nSe ajusta al largo del clip, con entrada y salida suaves. Si el clip "
        f"tiene voz, la música queda debajo (nivel {volume:g}) y baja cuando alguien habla."
    )


def _lines(lines: list[Any]) -> list[dict[str, Any]]:
    return [line if isinstance(line, dict) else line.model_dump() for line in lines]


def _describe_voiceover(project: str, video_path: str, **_: Any) -> str:
    return f"poner una locución sobre {storyboard.shown(project, video_path)}" + ("" if project == storyboard.WORKSPACE_PROJECT else f" en {project}")


def _preview_voiceover(
    project: str, video_path: str, lines: list[Any], voice: str = config.VOICEOVER_DEFAULT_VOICE,
    delivery: str | None = None, speed: float = 1.0, keep_original_sound: bool = False,
    adjustment_reason: str | None = None, captions: bool = False, **_: Any,
) -> str:
    spoken = "\n".join(f"{float(line.get('start_seconds', 0)):g}s  {line['text']}" for line in _lines(lines))
    how = f"voz {voice}, velocidad {speed:g}" + (f", {delivery}" if delivery else "")
    kept = "con el sonido original del clip de fondo" if keep_original_sound else "reemplazando el sonido original del clip"
    written = ", con subtítulos" if captions else ""
    return f"Sobre: {video_path} -- {how}, {kept}{written}\n\n{spoken}"



@dataclass(frozen=True)
class _Refused:
    """A voiceover the user approved that could not be laid on the clip: what was asked, and why not."""

    args: dict[str, Any]
    reason: str


def _what_changed(before: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """Every difference from the approved attempt that the user would hear or see, worked out here
    rather than left to the agent to report."""
    changes = []
    if before.get("video_path") != now.get("video_path"):
        changes.append(f"el clip: {before.get('video_path')} -> {now.get('video_path')}")
    names = (("voice", "la voz", config.VOICEOVER_DEFAULT_VOICE), ("speed", "la velocidad", 1.0), ("delivery", "el tono", None))
    for name, label, default in names:
        if before.get(name, default) != now.get(name, default):
            changes.append(f"{label}: {before.get(name, default)} -> {now.get(name, default)}")
    old, new = _lines(before.get("lines") or []), _lines(now.get("lines") or [])
    for number in range(1, max(len(old), len(new)) + 1):
        was = old[number - 1] if number <= len(old) else None
        is_ = new[number - 1] if number <= len(new) else None
        if was is None and is_ is not None:
            changes.append(f"línea {number} añadida: \"{is_['text']}\"")
        elif was is None:
            continue
        elif is_ is None:
            changes.append(f"línea {number} quitada: \"{was['text']}\"")
        else:
            if was["text"] != is_["text"]:
                changes.append(
                    f"línea {number} ({len(str(was['text']).split())} -> {len(str(is_['text']).split())} palabras): "
                    f"\"{was['text']}\" -> \"{is_['text']}\""
                )
            if float(was.get("start_seconds", 0)) != float(is_.get("start_seconds", 0)):
                changes.append(
                    f"inicio de la línea {number}: {float(was.get('start_seconds', 0)):g} s -> "
                    f"{float(is_.get('start_seconds', 0)):g} s"
                )
    return changes


def _retry_notice(refused: _Refused, now: dict[str, Any]) -> str:
    changes = _what_changed(refused.args, now)
    why = (now.get("adjustment_reason") or "").strip() or "(el asistente no dio motivo -- revisa los cambios de abajo)"
    listed = "\n".join(f"- {change}" for change in changes) or "- ninguno: es igual que antes y se rechazará otra vez"
    return (
        "REINTENTO -- DISTINTO DE LO QUE APROBASTE\n"
        f"La versión aprobada no se pudo aplicar: {refused.reason}\n"
        f"Por qué se cambió: {why}\n"
        f"Cambios:\n{listed}\n\n"
    )


def build(context: ToolContext) -> dict[str, Tool]:
    files = context.files
    credential = context.credentials.get(str(Provider.FAL))
    headers = {"Authorization": f"Key {credential.secret}"} if credential else {}

    async def send(
        http: httpx.AsyncClient, method: str, url: str, body: dict | None = None, signed: bool = True
    ) -> httpx.Response:
        try:
            response = await http.request(method, url, json=body, headers=headers if signed else None)
        except httpx.HTTPError as exc:
            raise FalError(f"fal could not be reached: {exc}") from exc
        if response.is_error:
            raise FalError(_reason(response))
        return response

    async def upload(http: httpx.AsyncClient, name: str, data: bytes, content_type: str) -> str:
        """Puts a source file on fal's CDN; the endpoints take sources as URLs."""
        token = (await send(http, "POST", config.UPLOAD_TOKEN_URL, {})).json()
        try:
            stored = await http.post(
                f"{token['base_url'].rstrip('/')}/files/upload",
                content=data,
                headers={
                    "Authorization": f"{token['token_type']} {token['token']}",
                    "Content-Type": content_type,
                    # a header takes ASCII only, and names here are often Spanish
                    "X-Fal-File-Name": quote(name),
                },
            )
        except (httpx.HTTPError, KeyError) as exc:
            raise FalError(f"the source file could not be uploaded to fal: {exc}") from exc
        if stored.is_error:
            raise FalError(f"the source file could not be uploaded to fal: {_reason(stored)}")
        return str(stored.json()["access_url"])

    async def load(http: httpx.AsyncClient, target: Any, path: str, limit: int) -> str:
        # a source may be in another project (project:<name>/<path>); results stay in target
        source, inner = await files.source(target, path)
        found, data = await files.read_bytes(source, inner, limit=limit)
        return await upload(http, found.name, data, found.content_type)

    async def cancel(http: httpx.AsyncClient, job: dict) -> None:
        """Asks fal to drop a job we have stopped waiting for, so it is not made and billed for
        nothing. Best effort: fal only cancels a job still in its queue; one already being made
        runs to its end, and whatever it answers, we are done with it."""
        url = job.get("cancel_url") or f"{str(job['status_url']).removesuffix('/status')}/cancel"
        try:
            outcome = (await send(http, "PUT", url)).json().get("status")
            logger.info("Asked fal to cancel the video job: %s", outcome)
        except (FalError, ValueError) as exc:
            logger.info("fal did not cancel the video job: %s", exc)

    async def run(http: httpx.AsyncClient, endpoint: str, body: dict) -> bytes | str:
        """Submits the job, polls it until done, and downloads the clip. A str is the
        message when it ran out of time."""
        job = (await send(http, "POST", f"{config.QUEUE_URL}/{endpoint}", body)).json()
        status_url, response_url = job.get("status_url"), job.get("response_url")
        if not status_url or not response_url:
            raise FalError(f"fal did not start a job: {str(job)[:300]}")

        # the one line per video that says how long it really takes: how long it waited in fal's
        # queue, how long it was being made, and the total
        started = time.monotonic()
        running_since: float | None = None
        length = body.get("duration", "default")
        try:
            while True:
                status = (await send(http, "GET", status_url)).json().get("status")
                if status == "COMPLETED":
                    break
                if status != "IN_QUEUE" and running_since is None:
                    running_since = time.monotonic()
                # the user pressed Stop: not at the end of this call, which can be many minutes
                if context.should_stop is not None and await context.should_stop():
                    logger.info(
                        "Video stopped by the user after %.0fs (status %s): endpoint=%s seconds=%s",
                        time.monotonic() - started, status, endpoint, length,
                    )
                    await cancel(http, job)
                    return STOPPED
                if time.monotonic() - started >= config.TIMEOUT_SECONDS:
                    logger.warning(
                        "Video abandoned after %.0fs (status %s): endpoint=%s seconds=%s",
                        time.monotonic() - started, status, endpoint, length,
                    )
                    await cancel(http, job)
                    return (
                        f"The video was still being made after {config.TIMEOUT_SECONDS // 60} minutes "
                        "and was abandoned. Tell the user; try a shorter clip or another model."
                    )
                await asyncio.sleep(config.POLL_SECONDS)
        except asyncio.CancelledError:
            # the worker is stopping: nobody will collect this clip
            await asyncio.shield(cancel(http, job))
            raise
        finished = time.monotonic()

        # a job that failed on fal's side answers here with its error
        result = (await send(http, "GET", response_url)).json()
        url = (result.get("video") or {}).get("url")
        if not url:
            raise FalError(f"no video came back: {str(result)[:300]}")
        clip = (await send(http, "GET", url, signed=False)).content
        queued = (running_since or finished) - started
        logger.info(
            "Video made: endpoint=%s seconds=%s queued=%.0fs generating=%.0fs total=%.0fs size=%s bytes",
            endpoint, length, queued, finished - (running_since or finished), time.monotonic() - started, f"{len(clip):,}",
        )
        return clip

    async def make(
        project: str, output_path: str, model: str, endpoint_of: Any, inputs: Any, shape: str | None = None
    ) -> str | ToolOutput:
        """Everything the three tools share: the project is found before anything is paid
        for, the sources go up, the job runs, and the clip is saved."""
        target = await files.project(project)
        path = _mp4(output_path)
        try:
            async with httpx.AsyncClient(timeout=config.REQUEST_TIMEOUT_SECONDS) as http:
                body = await inputs(http, target)
                made = await run(http, endpoint_of(config.MODELS_BY_KEY[model]), body)
        except FalError as exc:
            logger.warning("Making the video failed: model=%s output=%s: %s", model, path, exc)
            return f"Making the video failed: {exc}"
        if isinstance(made, str):
            return made
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        return await look(made, f"Made with {_label(model)}: saved {target.name}/{path} ({saved.size_bytes:,} bytes)", shape)

    async def follows_storyboard(
        project: str, storyboard_path: str = "", shots: list[int] | None = None,
        aspect_ratio: str | None = None, **_: Any,
    ) -> str | None:
        """Checked before the user is asked: a generated clip is one of an approved storyboard's shots."""
        board = await approved_storyboard(files, project, storyboard_path)
        if isinstance(board, str):
            return board
        return storyboard.mismatch_generated(board, aspect_ratio, list(shots or []))

    async def generate_video(
        project: str,
        prompt: str,
        output_path: str,
        storyboard_path: str = "",
        shots: list[int] | None = None,
        seconds: int | None = None,
        aspect_ratio: str = "16:9",
        model: str = config.DEFAULT_MODEL,
    ) -> str | ToolOutput:
        if credential is None:
            return NO_KEY
        model = _option(model, config.TEXT_MODELS, config.DEFAULT_MODEL)
        chosen = config.MODELS_BY_KEY[model]

        async def inputs(http: httpx.AsyncClient, target: Any) -> dict:
            ratio = {"aspect_ratio": aspect_ratio} if aspect_ratio in chosen.aspect_ratios else {}
            return {"prompt": prompt, **_seconds(chosen, seconds), **ratio}

        return await make(project, output_path, model, lambda m: m.text, inputs, aspect_ratio)

    async def animate_image(
        project: str,
        image_path: str,
        prompt: str,
        output_path: str,
        storyboard_path: str = "",
        shots: list[int] | None = None,
        end_image_path: str | None = None,
        seconds: int | None = None,
        model: str = config.DEFAULT_MODEL,
        aspect_ratio: str | None = None,
    ) -> str | ToolOutput:
        if credential is None:
            return NO_KEY
        model = _option(model, config.IMAGE_MODELS, config.DEFAULT_MODEL)
        chosen = config.MODELS_BY_KEY[model]
        if aspect_ratio:
            # the image sets the clip's frame: a wrong one is refused here, before fal is paid
            source, inner = await files.source(await files.project(project), image_path)
            _found, picture = await files.read_bytes(source, inner, limit=config.MAX_IMAGE_BYTES)
            wrong = _wrong_shape(picture, aspect_ratio)
            if wrong:
                return wrong

        async def inputs(http: httpx.AsyncClient, target: Any) -> dict:
            body = {
                "prompt": prompt,
                chosen.image_field: await load(http, target, image_path, config.MAX_IMAGE_BYTES),
                **_seconds(chosen, seconds),
            }
            if end_image_path:
                body["end_image_url"] = await load(http, target, end_image_path, config.MAX_IMAGE_BYTES)
            return body

        return await make(project, output_path, model, lambda m: m.image, inputs, aspect_ratio)

    async def edit_video(
        project: str,
        video_path: str,
        prompt: str,
        output_path: str,
        reference_image_paths: list[str] | None = None,
        model: str = config.DEFAULT_MODEL,
    ) -> str | ToolOutput:
        if credential is None:
            return NO_KEY
        model = _option(model, config.EDIT_MODELS, config.DEFAULT_MODEL)

        async def inputs(http: httpx.AsyncClient, target: Any) -> dict:
            body: dict[str, Any] = {
                "prompt": prompt,
                "video_url": await load(http, target, video_path, config.MAX_VIDEO_BYTES),
            }
            if reference_image_paths:
                body["image_urls"] = [
                    await load(http, target, path, config.MAX_IMAGE_BYTES) for path in reference_image_paths[:4]
                ]
            return body

        return await make(project, output_path, model, lambda m: m.edit, inputs)

    async def lip_sync_video(
        project: str, video_path: str, output_path: str, model: str = config.DEFAULT_LIPSYNC
    ) -> str | ToolOutput:
        if credential is None:
            return NO_KEY
        model = _option(model, config.LIPSYNC_MODELS, config.DEFAULT_LIPSYNC)
        chosen = config.LIPSYNC_BY_KEY[model]
        target = await files.project(project)
        path = _mp4(output_path)
        source, inner = await files.source(target, video_path)
        found, clip = await files.read_bytes(source, inner, limit=config.MAX_VIDEO_BYTES)
        # checked here, before fal is paid: the clip must carry the voice, and fit the model
        try:
            track, info = await sound.voice_track(clip)
        except (overlay.OverlayError, ValueError) as exc:
            return f"Nothing was made or paid for: {exc}"
        too_far = _too_far(chosen, info)
        if too_far:
            fits = [key for key, other in config.LIPSYNC_BY_KEY.items() if _too_far(other, info) is None]
            return f"Nothing was made or paid for: {too_far}. Call again with model {' or '.join(fits)}."
        try:
            async with httpx.AsyncClient(timeout=config.REQUEST_TIMEOUT_SECONDS) as http:
                body = {
                    "video_url": await upload(http, found.name, clip, found.content_type),
                    "audio_url": await upload(http, "voice.wav", track, "audio/wav"),
                }
                made = await run(http, chosen.endpoint, body)
        except FalError as exc:
            logger.warning("Lip sync failed: model=%s output=%s: %s", model, path, exc)
            return f"The lip sync failed: {exc}"
        if isinstance(made, str):
            return made
        try:
            made = await sound.restore_track(made, clip)
        except (overlay.OverlayError, ValueError) as exc:
            # the model's own copy of the voice stays; it is the same words
            logger.warning("The voice could not be put back after lip sync: %s", exc)
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        said = (
            f"Lips matched with {chosen.label} ({model}): saved {target.name}/{path} ({saved.size_bytes:,} bytes), "
            "with the clip's voice kept exactly. In the frames, also check that the mouth is open on "
            "some and closed on others and that the face is not smeared or doubled"
        )
        return await look(made, said, None)

    return {
        GenerateVideo.__name__: Tool(
            schema=GenerateVideo,
            handler=generate_video,
            requires_approval=True,
            always_ask=True,
            choices={"model": config.TEXT_MODELS},
            describe=_describe_generate,
            preview=_preview_generate,
            check=follows_storyboard,
        ),
        AnimateImage.__name__: Tool(
            schema=AnimateImage,
            handler=animate_image,
            requires_approval=True,
            always_ask=True,
            choices={"model": config.IMAGE_MODELS},
            describe=_describe_animate,
            preview=_preview_animate,
            check=follows_storyboard,
        ),
        EditVideo.__name__: Tool(
            schema=EditVideo,
            handler=edit_video,
            requires_approval=True,
            always_ask=True,
            choices={"model": config.EDIT_MODELS},
            describe=_describe_edit,
            preview=_preview_edit,
        ),
        LipSyncVideo.__name__: Tool(
            schema=LipSyncVideo,
            handler=lip_sync_video,
            requires_approval=True,
            always_ask=True,
            choices={"model": config.LIPSYNC_MODELS},
            describe=_describe_lip_sync,
            preview=_preview_lip_sync,
        ),
    }


def build_local(context: ToolContext, motion: Any = None) -> dict[str, Tool]:
    files = context.files
    credential = context.credentials.get(str(Provider.OPENAI))
    fal = context.credentials.get(str(Provider.FAL))
    motion = motion or motion_client.from_settings()

    async def destination(
        project: str, video_path: str, output_path: str | None, suffix: str, overwrite: bool
    ) -> str | tuple[Any, str, bytes]:
        """Where the result goes and the clip it is made from, or the message saying why not."""
        target = await files.project(project)
        source, inner = await files.source(target, video_path)
        default = PurePosixPath(inner.strip("/"))
        wanted = output_path
        if wanted and (ref := html_images.project_ref(wanted)):
            wanted = ref[1]
        path = _mp4(wanted or str(default.with_name(f"{default.stem}{suffix}.mp4")))
        try:
            existing = await files.entry(target, path)
        except NotFoundError:
            existing = None
        except ValidationError as exc:
            return (
                f"output_path '{path}' cannot be used: {exc.message}. Give a plain path inside the "
                "project, such as 'gre-final.mp4', with no project: prefix and none of < > : \" \\ | ? *"
            )
        # a background task's own folder is nobody else's: a name taken there is just replaced
        if existing is not None and not overwrite and target.name != storyboard.WORKSPACE_PROJECT and isinstance(existing, ProjectFile):
            return (
                f"{target.name}/{path} already exists. Pick another output_path, or pass "
                "overwrite=true if the user wants it replaced."
            )
        _, clip = await files.read_bytes(source, inner, limit=config.MAX_VIDEO_BYTES)
        return target, path, clip

    async def add_text_to_video(
        project: str,
        video_path: str,
        texts: list[dict[str, Any]],
        position: str = "bottom",
        output_path: str | None = None,
        size: int | None = None,
        color: str = "white",
        font: str = "sans-bold",
        box: str | None = None,
        box_opacity: float = 0.6,
        margin: int | None = None,
        max_width: float = 0.9,
        fade_seconds: float = 0.25,
        overwrite: bool = False,
    ) -> str:
        placed = await destination(project, video_path, output_path, "-con-texto", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        cards = [
            overlay.Card(
                text=str(t["text"]), start=float(t.get("start_seconds", 0)),
                end=None if t.get("end_seconds") is None else float(t["end_seconds"]),
                position=str(t.get("position") or position),
            )
            for t in (card if isinstance(card, dict) else card.model_dump() for card in texts)
        ]
        style = overlay.Style(
            size=size, color=color, font=font, box=box, box_opacity=box_opacity,
            margin=margin, max_width=max_width, fade=fade_seconds,
        )
        try:
            made, info = await overlay.burn_text(clip, cards, style)
        except (overlay.OverlayError, ValueError) as exc:
            return f"Could not add the text: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        return (
            f"Saved {target.name}/{path} ({len(cards)} text{'' if len(cards) == 1 else 's'} on a "
            f"{info.width}x{info.height} clip of {info.seconds:.1f}s, {saved.size_bytes:,} bytes)"
        )

    async def add_logo_to_video(
        project: str,
        video_path: str,
        logo_path: str,
        output_path: str | None = None,
        position: str = "bottom-right",
        scale: float = 0.22,
        opacity: float = 1.0,
        margin: int | None = None,
        start_seconds: float = 0,
        end_seconds: float | None = None,
        fade_seconds: float = 0.25,
        overwrite: bool = False,
    ) -> str:
        placed = await destination(project, video_path, output_path, "-con-logo", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        source, inner = await files.source(target, logo_path)
        _, logo = await files.read_bytes(source, inner, limit=config.MAX_IMAGE_BYTES)
        try:
            made, info = await overlay.burn_logo(
                clip, logo, position=position, scale=scale, opacity=opacity, margin=margin,
                start=start_seconds, end=end_seconds, fade=fade_seconds,
            )
        except (overlay.OverlayError, ValueError) as exc:
            logger.warning("Could not add the logo to %s/%s: %s", target.name, path, exc)
            return f"Could not add the logo: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        return (
            f"Saved {target.name}/{path}: the logo at {position} on a {info.width}x{info.height} clip of "
            f"{info.seconds:.1f}s, {saved.size_bytes:,} bytes"
        )

    async def compose_video(
        project: str,
        scenes: list[Any],
        output_path: str,
        aspect_ratio: str = "16:9",
        fit: str = "cover",
        motion: str = "none",
        transition: str = "cut",
        transition_seconds: float = 0.5,
        overwrite: bool = False,
    ) -> str | ToolOutput:
        target = await files.project(project)
        wanted = output_path
        if ref := html_images.project_ref(wanted):
            wanted = ref[1]
        path = _mp4(wanted)
        try:
            existing = await files.entry(target, path)
        except NotFoundError:
            existing = None
        except ValidationError as exc:
            return f"output_path '{path}' cannot be used: {exc.message}. Give a plain path inside the project."
        # a background task's own folder is nobody else's: a name taken there is just replaced
        if existing is not None and not overwrite and target.name != storyboard.WORKSPACE_PROJECT and isinstance(existing, ProjectFile):
            return (
                f"{target.name}/{path} already exists. Pick another output_path, or pass "
                "overwrite=true if the user wants it replaced."
            )

        pieces: list[compose.Scene] = []
        total = 0
        for item in (scene if isinstance(scene, dict) else scene.model_dump() for scene in scenes):
            reference = str(item["source_path"])
            try:
                source, inner = await files.source(target, reference)
                video = compose.is_video(inner)
                _, data = await files.read_bytes(
                    source, inner, limit=config.MAX_VIDEO_BYTES if video else config.MAX_IMAGE_BYTES
                )
            except (NotFoundError, ValidationError) as exc:
                return f"Could not join the scenes: '{reference}' cannot be read ({exc.message}). Nothing was saved."
            total += len(data)
            if total > config.COMPOSE_MAX_TOTAL_BYTES:
                return "Could not join the scenes: together they are too large. Use fewer or smaller ones."
            seconds = item.get("seconds")
            pieces.append(compose.Scene(data, PurePosixPath(inner).name, video, None if seconds is None else float(seconds)))

        try:
            made, length, shown = await compose.compose(
                pieces, aspect_ratio, fit, motion, transition, float(transition_seconds)
            )
        except (overlay.OverlayError, ValueError) as exc:
            logger.warning("Could not compose %s/%s: %s", target.name, path, exc)
            return f"Could not join the scenes: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        listing = "; ".join(
            f"{number}. {piece.name} ({'clip' if piece.is_video else 'picture'}, {seconds:.1f}s)"
            for number, (piece, seconds) in enumerate(zip(pieces, shown, strict=True), start=1)
        )
        return await look(
            made,
            f"Saved {target.name}/{path}: {len(pieces)} scene{'' if len(pieces) == 1 else 's'}, ALL of them used, "
            f"{length:.1f}s, {aspect_ratio}, no sound, {saved.size_bytes:,} bytes. Scenes in order: {listing}",
            aspect_ratio,
        )

    async def plan_pictures(target: Any, plan: Any, theme: str | None) -> dict[str, str] | str:
        """The pictures a motion plan names, as data addresses its page can draw (it has no network),
        or what to tell the agent."""
        if theme != "brand":
            return {}
        found: dict[str, str] = {}
        size = 0
        for path in motion_plan.image_paths(plan):
            try:
                source, inner = await files.source(target, path)
                _, data = await files.read_bytes(source, inner, limit=config.MAX_IMAGE_BYTES)
            except (NotFoundError, ValidationError) as exc:
                return (
                    f"the plan's picture '{path}' cannot be read ({exc.message}). Give a picture of the project, "
                    "or project:<name>/<path>."
                )
            try:
                found[path] = motion_plan.inline_picture(data, PurePosixPath(inner).name)
            except ValueError as exc:
                return f"the plan's picture '{path}' cannot be used: {exc}."
            size += len(found[path])
            if size > motion_plan.PICTURE_BUDGET:
                return "the plan's pictures are too large together: use fewer or smaller ones."
        return found

    async def scene_follows_storyboard(
        project: str, storyboard_path: str = "", seconds: float = 0, aspect_ratio: str = "16:9",
        theme: str | None = None, html: str | None = None, plan: Any = None, **_: Any,
    ) -> str | None:
        """Checked before the user is asked: the scene is the approved storyboard's, a plan passes
        the editor's critique, and its words are drawn into the world rather than laid over it."""
        board = await approved_storyboard(files, project, storyboard_path)
        if isinstance(board, str):
            return board
        if wrong := storyboard.mismatch_code(board, float(seconds), aspect_ratio, theme):
            return wrong
        try:
            page = _scene_page(html, plan, theme, float(seconds), _spans(board))
        except ValueError as exc:
            return str(exc)
        return _overlaid_text(page)

    async def render_code_video(
        project: str,
        output_path: str,
        summary: str,
        seconds: float,
        html: str | None = None,
        plan: Any = None,
        storyboard_path: str = "",
        aspect_ratio: str = "16:9",
        resolution: str = "720p",
        fps: int = 30,
        theme: str | None = None,
        overwrite: bool = False,
    ) -> str | ToolOutput:
        board = await approved_storyboard(files, project, storyboard_path)
        target = await files.project(project)
        pictures = await plan_pictures(target, plan, theme)
        if isinstance(pictures, str):
            return pictures
        try:
            page = _scene_page(html, plan, theme, seconds, _spans(board), pictures)
        except ValueError as exc:
            return f"{exc}"
        wanted = output_path
        if ref := html_images.project_ref(wanted):
            wanted = ref[1]
        path = _mp4(wanted)
        try:
            existing = await files.entry(target, path)
        except NotFoundError:
            existing = None
        except ValidationError as exc:
            return f"output_path '{path}' cannot be used: {exc.message}. Give a plain path inside the project."
        # a background task's own folder is nobody else's: a name taken there is just replaced
        if existing is not None and not overwrite and target.name != storyboard.WORKSPACE_PROJECT and isinstance(existing, ProjectFile):
            return (
                f"{target.name}/{path} already exists. Pick another output_path, or pass "
                "overwrite=true if the user wants it replaced."
            )
        width, height = _scene_size(aspect_ratio, resolution)
        try:
            request = VideoRequest(html=page, width=width, height=height, fps=fps, seconds=seconds, theme=theme)
            made = await motion.video(request)
        except MotionUnavailable as exc:
            logger.warning("The motion service is not available: %s", exc)
            return NO_MOTION
        except MotionFailed as exc:
            logger.warning("The motion service failed: %s", exc)
            return MOTION_FAILED
        except ValueError as exc:
            logger.warning("A scene could not be rendered for %s/%s: %s", target.name, path, exc)
            return f"The scene could not be rendered: {exc}. Fix the code and call again."
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        said = f"Saved {target.name}/{path}: {width}x{height}, {seconds:g}s at {fps} fps, no sound, {saved.size_bytes:,} bytes"
        if theme == "brand" and (voice := motion_plan.voice_lines(plan)):
            said += ". The plan has a voice: add it with AddVoiceoverToVideo, lines=" + json.dumps(voice, ensure_ascii=False)
        return await look_scene(made, said, board if isinstance(board, dict) else None)

    async def draw_storyboard(
        project: str,
        kind: str,
        aspect_ratio: str,
        shots: list[dict[str, Any]],
        path: str = "storyboard.jpg",
        html: str | None = None,
        plan: Any = None,
        theme: str | None = None,
    ) -> str | ToolOutput:
        if wrong := storyboard.picture_problems(
            {"project": project, "kind": kind, "aspect_ratio": aspect_ratio, "shots": shots, "path": path,
             "html": html, "plan": plan, "theme": theme}
        ):
            return wrong
        target = await files.project(project)
        wanted = path.strip().strip("/")
        if ref := html_images.project_ref(wanted):
            wanted = ref[1]
        spans = [(float(shot["start_seconds"]), float(shot["end_seconds"])) for shot in shots]
        labels = [storyboard.picture_label(n, start, end) for n, (start, end) in enumerate(spans, start=1)]
        columns = 6 if aspect_ratio in ("9:16", "3:4") else 3
        if kind == "code":
            inlined = await plan_pictures(target, plan, theme)
            if isinstance(inlined, str):
                return inlined
            try:
                page = _scene_page(html, plan, theme, spans[-1][1], spans, inlined)
            except ValueError as exc:
                return f"{exc}"
        try:
            if kind == "code":
                sheet = await _scene_pictures(motion, page, theme, aspect_ratio, spans, labels, columns)
            else:
                if fal is None:
                    return "Sketching a generated video's shots needs a fal key, and none has been set up for this organization."
                prompts = [str(shot.get("prompt", "")) for shot in shots]
                sketched = await sketches.make(fal.secret, prompts, aspect_ratio, context.should_stop)
                sheet = overlay.picture_sheet(sketched, labels, height=480, columns=columns)
        except MotionUnavailable as exc:
            logger.warning("The motion service is not available: %s", exc)
            return NO_MOTION
        except MotionFailed as exc:
            logger.warning("The motion service failed: %s", exc)
            return MOTION_FAILED
        except sketches.SketchError as exc:
            return f"The sketches could not be made: {exc}"
        except ValueError as exc:
            return f"The scene could not be drawn: {exc}. Fix the code and call again."
        try:
            _, before = await files.read_bytes(target, wanted, limit=config.MAX_IMAGE_BYTES)
        except (NotFoundError, ValidationError):
            before = None
        saved = await files.write(target, wanted, sheet, overwrite=True, content_type="image/jpeg")
        return ToolOutput(
            text=(
                f"Saved {target.name}/{wanted} ({saved.size_bytes:,} bytes): {len(shots)} pictures, one per shot. "
                f"{UNCHANGED_PICTURES if before == sheet else ''}"
                f"{STORYBOARD_PICTURES_CHECKLIST} {_rubric(plan, theme)} "
                "When they are right, call CreateStoryboard with "
                f"pictures_path='{wanted}'."
            ),
            images=(ToolImage(base64.b64encode(sheet).decode("ascii"), "image/jpeg"),),
        )

    async def storyboard_problems(**args: Any) -> str | None:
        if wrong := storyboard.problems(args):
            return wrong
        target = await files.project(str(args.get("project")))
        wanted = str(args.get("pictures_path", "")).strip().strip("/")
        if ref := html_images.project_ref(wanted):
            wanted = ref[1]
        try:
            found = await files.entry(target, wanted)
        except (NotFoundError, ValidationError):
            found = None
        if not isinstance(found, ProjectFile):
            return (
                f"there is no picture sheet at {target.name}/{wanted}. Draw the storyboard with DrawStoryboard "
                "first and pass the path it saved as pictures_path."
            )
        return None

    async def create_storyboard(**args: Any) -> str:
        """Runs once the user has approved the storyboard: it is saved for the video tools to follow."""
        board = storyboard.parse(args)
        if isinstance(board, str):
            return board
        target = await files.project(board.project)
        path = board.path.strip().strip("/")
        if ref := html_images.project_ref(path):
            path = ref[1]
        document = json.dumps(storyboard.document(args), ensure_ascii=False, indent=2).encode("utf-8")
        await files.write(target, path, document, overwrite=True, content_type="application/json")
        readable = str(PurePosixPath(path).with_suffix(".md"))
        await files.write(target, readable, storyboard.markdown(args).encode("utf-8"), overwrite=True, content_type="text/markdown")
        return (
            f"The user APPROVED the storyboard; saved {target.name}/{path} (and {readable} for people to read). "
            f"Make the video exactly as it says, shot by shot, with storyboard_path='{path}'. Anything you change "
            "from it needs a new storyboard approved first."
        )

    async def add_music_to_video(
        project: str,
        video_path: str,
        prompt: str | None = None,
        music_path: str | None = None,
        output_path: str | None = None,
        volume: float = 0.35,
        overwrite: bool = False,
    ) -> str:
        placed = await destination(project, video_path, output_path, "-con-musica", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        try:
            if music_path:
                source, inner = await files.source(target, music_path)
                _, track = await files.read_bytes(source, inner, limit=config.MAX_MUSIC_BYTES)
                made_by = f"the file {music_path}"
            else:
                info = await overlay.probe_bytes(clip)
                track = await music.make(fal.secret, str(prompt), info.seconds, context.should_stop)  # type: ignore[union-attr]
                made_by = "music made to measure"
                # the track is kept beside the video, so it can be reused or swapped
                await files.write(
                    target, str(PurePosixPath(path).with_suffix(".mp3")), track, overwrite=True, content_type="audio/mpeg"
                )
            made, info = await sound.lay_music(clip, track, volume)
        except (music.MusicError, overlay.OverlayError, ValueError) as exc:
            logger.warning("Could not add music to %s/%s: %s", target.name, path, exc)
            return f"Could not add the music: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        under = "under the clip's voice, dipping while it speaks" if info.audio else "on its own"
        return f"Saved {target.name}/{path}: {made_by}, {under}, {info.seconds:.1f}s, {saved.size_bytes:,} bytes"

    def music_problems(prompt: str | None = None, music_path: str | None = None, **_: Any) -> str | None:
        if bool(prompt and prompt.strip()) == bool(music_path):
            return "give either prompt (music made to measure) or music_path (a file to use), exactly one of them."
        if not music_path and fal is None:
            return (
                "making music needs a fal key, and none has been set up for this organization. Use a music file "
                "the user has (music_path), or tell them Xplorers sets keys up."
            )
        return None

    async def read_video_theme(theme: str) -> str:
        if theme not in themes.KEYS:
            return f"No theme named '{theme}'. The themes are: {', '.join(themes.KEYS)}."
        return themes.guide(theme)

    async def remove_video_audio(
        project: str, video_path: str, output_path: str | None = None, overwrite: bool = False
    ) -> str:
        placed = await destination(project, video_path, output_path, "-sin-audio", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        try:
            made, info = await sound.drop_audio(clip)
        except (overlay.OverlayError, ValueError) as exc:
            return f"Could not remove the sound: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        note = "" if info.audio else " (it had no sound already)"
        return (
            f"Saved {target.name}/{path}: a silent {info.width}x{info.height} clip of "
            f"{info.seconds:.1f}s, {saved.size_bytes:,} bytes{note}"
        )

    async def add_voiceover_to_video(
        project: str,
        video_path: str,
        lines: list[Any],
        output_path: str | None = None,
        voice: str = config.VOICEOVER_DEFAULT_VOICE,
        delivery: str | None = None,
        speed: float = 1.0,
        keep_original_sound: bool = False,
        original_volume: float = 0.25,
        overwrite: bool = False,
        adjustment_reason: str | None = None,
        captions: bool = False,
    ) -> str:
        if credential is None:
            return NO_OPENAI_KEY
        asked = {
            "video_path": video_path, "lines": _lines(lines), "voice": voice,
            "speed": speed, "delivery": delivery,
        }
        placed = await destination(project, video_path, output_path, "-con-voz", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        said = _lines(lines)
        api = AsyncOpenAI(api_key=credential.secret, timeout=config.VOICEOVER_REQUEST_TIMEOUT_SECONDS, max_retries=5)
        groups = 0
        try:
            spoken = []
            for line in said:
                key = (str(line["text"]), voice, speed, delivery)
                if key not in voices:  # a retry does not pay again for a line it did not change
                    voices[key] = await speech.speak(api, str(line["text"]), voice, speed, delivery)
                spoken.append(sound.Spoken(voices[key], float(line.get("start_seconds", 0)), str(line["text"])))
            made, info, voiced = await sound.lay_voice(clip, spoken, keep_original_sound, original_volume)
            if captions:
                ordered = sorted(said, key=lambda line: float(line.get("start_seconds", 0)))
                written = [
                    (str(line["text"]), start, end)
                    for line, start, end in zip(ordered, voiced.starts, voiced.ends, strict=True)
                ]
                made, _, groups = await captions_module.burn(made, written)
        except (speech.SpeechError, overlay.OverlayError, ValueError) as exc:
            logger.warning("Could not add the voice to %s/%s: %s", target.name, path, exc)
            # the next attempt on this project is shown to the user against this one
            refusals[project] = _Refused(asked, getattr(exc, "user", None) or str(exc))
            return f"Could not add the voice: {exc}"
        refusals.pop(project, None)
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        kept = " over the clip's own sound" if keep_original_sound and info.audio else ", replacing the clip's own sound"
        return (
            f"Saved {target.name}/{path}: {len(said)} line{'' if len(said) == 1 else 's'} spoken with the voice "
            f"{voice}{kept}, on a clip of {info.seconds:.1f}s; the last line ends at {max(voiced.ends):.1f}s "
            f"({saved.size_bytes:,} bytes)" + _moved([float(line.get("start_seconds", 0)) for line in said], voiced)
            + _pauses(voiced.starts, voiced)
            + (f"; subtitles written in {groups} groups of words, timed to the speech" if captions else "")
        )

    async def add_subtitles_to_video(
        project: str,
        video_path: str,
        lines: list[Any],
        output_path: str | None = None,
        color: str = "white",
        box: str | None = "black",
        overwrite: bool = False,
    ) -> str:
        placed = await destination(project, video_path, output_path, "-con-subtitulos", overwrite)
        if isinstance(placed, str):
            return placed
        target, path, clip = placed
        written = [
            (str(line["text"]), float(line["start_seconds"]), float(line["end_seconds"])) for line in _lines(lines)
        ]
        try:
            made, info, groups = await captions_module.burn(clip, written, color, box)
        except (overlay.OverlayError, ValueError) as exc:
            return f"Could not add the subtitles: {exc}"
        saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
        return (
            f"Saved {target.name}/{path}: {len(written)} line{'' if len(written) == 1 else 's'} written as {groups} groups of "
            f"words on a {info.width}x{info.height} clip of {info.seconds:.1f}s ({saved.size_bytes:,} bytes)"
        )

    async def reframe_video(
        project: str, video_path: str, shapes: list[str], mode: str = "fit", overwrite: bool = False
    ) -> str:
        made_files: list[str] = []
        problems: list[str] = []
        for shape in dict.fromkeys(shapes):
            placed = await destination(project, video_path, None, "-" + shape.replace(":", "x"), overwrite)
            if isinstance(placed, str):
                problems.append(f"{shape}: {placed}")
                continue
            target, path, clip = placed
            try:
                made, info, (width, height) = await reframe.make(clip, shape, mode)
            except (overlay.OverlayError, ValueError) as exc:
                problems.append(f"{shape}: {exc}")
                continue
            saved = await files.write(target, path, made, overwrite=True, content_type="video/mp4")
            made_files.append(f"{target.name}/{path} ({shape}, {width}x{height}, {saved.size_bytes:,} bytes)")
        if not made_files:
            return "No version was made. " + "; ".join(problems)
        said = "Saved " + "; ".join(made_files) + f", from the {mode} of the original"
        return said + (". Not made: " + "; ".join(problems) if problems else "")

    # A refused voiceover, kept for this run (a worker run builds its tools once), so the approval
    # of the retry shows the refusal and every change -- whether or not the agent explains it.
    refusals: dict[str, _Refused] = {}
    # what each line sounded like, for the length of this run
    voices: dict[tuple[str, str, float, str | None], bytes] = {}

    def preview_voiceover(**args: Any) -> str:
        refused = refusals.get(args.get("project", ""))
        notice = _retry_notice(refused, args) if refused else ""
        return notice + _preview_voiceover(**args)

    tools = {
        DrawStoryboard.__name__: Tool(schema=DrawStoryboard, handler=draw_storyboard),
        CreateStoryboard.__name__: Tool(
            schema=CreateStoryboard,
            handler=create_storyboard,
            requires_approval=True,
            always_ask=True,
            describe=storyboard.describe,
            preview=storyboard.preview,
            check=storyboard_problems,
        ),
        AddMusicToVideo.__name__: Tool(
            schema=AddMusicToVideo,
            handler=add_music_to_video,
            requires_approval=True,
            always_ask=True,
            describe=_describe_music,
            preview=_preview_music,
            check=music_problems,
        ),
        AddTextToVideo.__name__: Tool(schema=AddTextToVideo, handler=add_text_to_video),
        AddLogoToVideo.__name__: Tool(schema=AddLogoToVideo, handler=add_logo_to_video),
        AddSubtitlesToVideo.__name__: Tool(schema=AddSubtitlesToVideo, handler=add_subtitles_to_video),
        ReframeVideo.__name__: Tool(schema=ReframeVideo, handler=reframe_video),
        RemoveVideoAudio.__name__: Tool(schema=RemoveVideoAudio, handler=remove_video_audio),
        ComposeVideo.__name__: Tool(schema=ComposeVideo, handler=compose_video),
    }
    if motion_available(motion):
        tools[ReadVideoTheme.__name__] = Tool(schema=ReadVideoTheme, handler=read_video_theme)
        tools[RenderCodeVideo.__name__] = Tool(
            schema=RenderCodeVideo,
            handler=render_code_video,
            requires_approval=True,
            always_ask=True,
            describe=_describe_scene,
            preview=_preview_scene,
            check=scene_follows_storyboard,
        )
    if credential is not None:
        tools[AddVoiceoverToVideo.__name__] = Tool(
            schema=AddVoiceoverToVideo,
            handler=add_voiceover_to_video,
            requires_approval=True,
            always_ask=True,
            describe=_describe_voiceover,
            preview=preview_voiceover,
        )
    return tools


def _reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    detail = str(body.get("detail", body) if isinstance(body, dict) else response.text)[:300]
    if response.status_code in (401, 403):
        return f"the fal key was rejected or the account is locked ({detail}) -- tell the user an admin needs to check it"
    if response.status_code == 422:
        # usually the content policy, or an input the model could not use; the model can rephrase
        return f"fal refused the request: {detail}"
    if response.status_code == 429:
        return "fal's rate limit or the account's balance was hit"
    return f"fal answered {response.status_code}: {detail}"
