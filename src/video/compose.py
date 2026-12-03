"""Several pictures and clips cut into one video, with ffmpeg: the one way to use more than a
single image in a video, since the video models take at most a start and an end frame."""

import asyncio
import io
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from . import config, overlay

SHAPES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:3": (1440, 1080),
    "3:4": (1080, 1440),
}
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".webm")
FPS = 30
ZOOM_DEPTH = 0.15  # how much closer a picture ends than it began


@dataclass(frozen=True)
class Scene:
    """One piece of the video: a picture (shown for `seconds`) or a clip (all of it, or its
    first `seconds`)."""

    data: bytes
    name: str
    is_video: bool
    seconds: float | None = None


@dataclass(frozen=True)
class Shot:
    """A scene as it will be cut: the file ffmpeg reads and how long it is on screen."""

    path: Path
    seconds: float
    is_video: bool


def is_video(name: str) -> bool:
    return name.lower().endswith(VIDEO_SUFFIXES)


def _picture(data: bytes, name: str) -> bytes:
    """The picture as a plain RGB PNG: upright, no transparency, whatever it was saved as."""
    try:
        opened = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        opened.load()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise overlay.OverlayError(f"'{name}' could not be read as a picture (use a PNG, JPG or WebP)") from exc
    flat = Image.new("RGB", opened.size, "white")
    rgba = opened.convert("RGBA")
    flat.paste(rgba, mask=rgba.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, "PNG")
    return out.getvalue()


def _frame(width: int, height: int, fit: str) -> str:
    if fit == "contain":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
        )
    return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"


def _filter(index: int, shot: Shot, width: int, height: int, fit: str, motion: str) -> str:
    tail = f"setsar=1,fps={FPS},format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[v{index}]"
    if shot.is_video:
        return f"[{index}:v]{_frame(width, height, fit)},{tail}"
    if motion == "zoom":
        frames = max(round(shot.seconds * FPS), 1)
        zoom = (
            f"zoompan=z='1+{ZOOM_DEPTH}*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={width}x{height}:fps={FPS}"
        )
        return f"[{index}:v]{_frame(width * 2, height * 2, 'cover')},{zoom},{tail}"
    return f"[{index}:v]{_frame(width, height, fit)},{tail}"


def command(
    shots: list[Shot], width: int, height: int, fit: str, motion: str,
    transition: str, fade: float, target: Path,
) -> list[str]:
    args = [config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
    for shot in shots:
        if shot.is_video:
            args += ["-t", f"{shot.seconds:.3f}", "-i", str(shot.path)]
        elif motion == "zoom":
            args += ["-i", str(shot.path)]
        else:
            args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{shot.seconds:.3f}", "-i", str(shot.path)]

    parts = [_filter(index, shot, width, height, fit, motion) for index, shot in enumerate(shots)]
    if len(shots) == 1:
        parts.append("[v0]null[out]")
    elif transition == "fade" and fade > 0:
        joined, shown = "v0", shots[0].seconds
        for index in range(1, len(shots)):
            label = "out" if index == len(shots) - 1 else f"x{index}"
            parts.append(
                f"[{joined}][v{index}]xfade=transition=fade:duration={fade:.3f}:offset={shown - fade:.3f}[{label}]"
            )
            joined, shown = label, shown + shots[index].seconds - fade
    else:
        parts.append("".join(f"[v{index}]" for index in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[out]")

    return [
        *args, "-filter_complex", ";".join(parts), "-map", "[out]", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-movflags", "+faststart", str(target),
    ]


async def compose(
    scenes: list[Scene], shape: str, fit: str, motion: str, transition: str, fade: float
) -> tuple[bytes, float, list[float]]:
    """The video, its length in seconds, and how long each scene is on screen."""
    if shape not in SHAPES:
        raise overlay.OverlayError(f"the shape must be one of {', '.join(SHAPES)}")
    width, height = SHAPES[shape]

    with tempfile.TemporaryDirectory(prefix="video-compose-") as folder:
        root = Path(folder)
        shots: list[Shot] = []
        for index, scene in enumerate(scenes):
            if scene.is_video:
                path = root / f"scene{index}"
                path.write_bytes(scene.data)
                length = (await overlay.probe(path)).seconds
                seconds = min(scene.seconds, length) if scene.seconds else length
            else:
                path = root / f"scene{index}.png"
                path.write_bytes(await asyncio.to_thread(_picture, scene.data, scene.name))
                seconds = scene.seconds or config.COMPOSE_PICTURE_SECONDS
            if seconds <= 0:
                raise overlay.OverlayError(f"'{scene.name}' has no length to show")
            shots.append(Shot(path, seconds, scene.is_video))

        # a cross-fade needs room on both sides of every cut
        crossfade = min(fade, min(shot.seconds for shot in shots) / 2) if len(shots) > 1 else 0
        target = root / "result.mp4"
        code, _, err = await overlay.execute(
            command(shots, width, height, fit, motion, transition, crossfade, target),
            config.TEXT_TIMEOUT_SECONDS,
        )
        if code != 0 or not target.exists():
            raise overlay.OverlayError(f"ffmpeg could not join the scenes: {err.decode(errors='replace').strip()[-300:]}")
        faded = crossfade if transition == "fade" else 0
        seconds = sum(shot.seconds for shot in shots) - faded * (len(shots) - 1)
        return target.read_bytes(), seconds, [shot.seconds for shot in shots]
