"""The test set: every standard scene plan (src/video/themes/examples) rendered in every theme,
the way the motion service renders a video. They test the engine; what teaches the model is
src/video/themes/plans.md. Run it after changing the themes' pieces, people,
director or plan engine, and look at what comes out:

    python -m src.motion.gallery OUT_FOLDER [--stills] [--only podcast,cafe] [--themes blocks,neon]

--stills draws one picture a second on a sheet per scene and theme (quick); without it each
becomes a full .mp4. Needs what the motion service needs: Playwright's Chromium and ffmpeg."""

import argparse
import asyncio
import base64
import json
import struct
import sys
import zlib
from pathlib import Path

from src.motion import capture
from src.motion.schemas import VideoRequest
from src.video import motion_plan, scene_plan, themes

EXAMPLES = Path(themes.FOLDER) / "examples"
SIZES = {"16:9": (960, 540), "9:16": (540, 960), "1:1": (720, 720)}


def examples() -> dict[str, dict]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(EXAMPLES.glob("*.json"))}


LOGO = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 60"><rect width="60" height="60" rx="14" fill="#e0903c"/>'
    '<text x="76" y="42" font-family="sans-serif" font-size="34" font-weight="700" fill="#f6ede0">Kettle</text></svg>'
)


def product_png(size: int = 600) -> bytes:
    """A product-like picture drawn without a library: a gradient, a box with a band, a shadow."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            t = y / size
            r, g, b = int(60 + 120 * t), int(90 + 60 * t), int(170 - 70 * t)
            dx, dy = x - size * 0.5, y - size * 0.55
            if abs(dx) < size * 0.2 and abs(dy) < size * 0.3:
                r, g, b = (224, 144, 60) if abs(dy + size * 0.05) < size * 0.07 else (245, 240, 230)
            elif dx * dx + dy * dy < (size * 0.3) ** 2:
                r, g, b = max(0, r - 25), max(0, g - 25), max(0, b - 25)
            rows += bytes((r, g, b))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b"")


def pictures(plan: dict) -> dict[str, str]:
    png = "data:image/png;base64," + base64.b64encode(product_png()).decode("ascii")
    svg = "data:image/svg+xml;base64," + base64.b64encode(LOGO.encode()).decode("ascii")
    return {path: svg if path.endswith(".svg") else png for path in motion_plan.image_paths(plan)}


def problems(example: dict) -> str | None:
    checker = motion_plan if example.get("theme") == "brand" else scene_plan
    return checker.problems(example["plan"], float(example["seconds"]))


def request(example: dict, theme: str, stills: bool) -> VideoRequest:
    width, height = SIZES[example["aspect_ratio"]]
    seconds = float(example["seconds"])
    page = (
        motion_plan.page(example["plan"], seconds, pictures(example["plan"]))
        if theme == "brand"
        else scene_plan.page(example["plan"], seconds)
    )
    return VideoRequest(
        html=page, width=width, height=height, fps=24, seconds=seconds,
        theme=theme, times=moments(seconds) if stills else None,
    )


def moments(seconds: float) -> list[float]:
    count = min(12, max(1, int(seconds)))
    return [seconds / count * (n + 0.5) for n in range(count)]


async def run(out: Path, stills: bool, only: list[str] | None, chosen: list[str]) -> int:
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for name, example in examples().items():
        if only and name not in only:
            continue
        if wrong := problems(example):
            print(f"{name}: {wrong}")
            failed += 1
            continue
        own = ["brand"] if example.get("theme") == "brand" else [t for t in chosen if t != "brand"]
        for theme in (t for t in own if t in chosen):
            try:
                made, frames = await capture.render(request(example, theme, stills))
            except Exception as exc:  # noqa: BLE001 -- report every scene, then fail
                print(f"{name} / {theme}: FAILED {exc}")
                failed += 1
                continue
            target = out / f"{name}-{theme}.mp4"
            target.write_bytes(made)
            print(f"{name} / {theme}: {frames} frames -> {target}")
    return failed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--stills", action="store_true")
    parser.add_argument("--only", default="")
    parser.add_argument("--themes", default=",".join(themes.KEYS))
    args = parser.parse_args()
    only = [n for n in args.only.split(",") if n] or None
    failed = asyncio.run(run(args.out, args.stills, only, [t for t in args.themes.split(",") if t]))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
