"""The same video in another shape. A video made for a reel is wanted in the feed and on YouTube
too: the picture is fitted whole over a blurred copy of itself (nothing is cut off), or cropped to
fill the new shape. The sound is kept as it is."""

import tempfile
from pathlib import Path

from . import config, overlay

SHAPES = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5)}
MODES = ("fit", "crop")
SAME_SHAPE = 0.02


def _even(value: float) -> int:
    return max(2, round(value / 2) * 2)


def size_for(info: overlay.VideoInfo, shape: str) -> tuple[int, int]:
    """The new picture's size: as many pixels along its longer side as the source has on its own."""
    across, down = SHAPES[shape]
    long = max(info.width, info.height)
    if across == down:
        side = _even(min(info.width, info.height))
        return side, side
    scale = long / max(across, down)
    return _even(across * scale), _even(down * scale)


def is_same_shape(info: overlay.VideoInfo, shape: str) -> bool:
    across, down = SHAPES[shape]
    return abs(info.width / info.height - across / down) < SAME_SHAPE


def command(source: Path, target: Path, width: int, height: int, mode: str) -> list[str]:
    if mode == "crop":
        graph = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1[v]"
    else:
        graph = (
            f"[0:v]split=2[a][b];[a]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},boxblur=28:4,eq=brightness=-0.08[back];"
            f"[b]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
            f"[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
    return [
        config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
        "-filter_complex", graph, "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart", str(target),
    ]


async def make(data: bytes, shape: str, mode: str) -> tuple[bytes, overlay.VideoInfo, tuple[int, int]]:
    """The clip in the shape asked, the source's info and the new size."""
    if shape not in SHAPES:
        raise overlay.OverlayError(f"{shape} is not a shape this makes: use {', '.join(SHAPES)}")
    if mode not in MODES:
        raise overlay.OverlayError(f"mode must be fit or crop, not {mode}")
    with tempfile.TemporaryDirectory(prefix="video-reframe-") as folder:
        root = Path(folder)
        source, target = root / "source", root / "result.mp4"
        source.write_bytes(data)
        info = await overlay.probe(source)
        if is_same_shape(info, shape):
            raise overlay.OverlayError(f"the video is already {shape} ({info.width}x{info.height})")
        width, height = size_for(info, shape)
        code, _, err = await overlay.execute(command(source, target, width, height, mode), config.TEXT_TIMEOUT_SECONDS)
        if code != 0 or not target.exists():
            raise overlay.OverlayError(f"ffmpeg could not make the {shape} version: {err.decode(errors='replace').strip()[-300:]}")
        return target.read_bytes(), info, (width, height)
