"""The test set: every standard scene plan (src/video/themes/examples) rendered in every theme,
the way the motion service renders a video. Run it after changing the themes' pieces, people,
director or plan engine, and look at what comes out:

    python -m src.motion.gallery OUT_FOLDER [--stills] [--only podcast,cafe] [--themes blocks,neon]

--stills draws one picture a second on a sheet per scene and theme (quick); without it each
becomes a full .mp4. Needs what the motion service needs: Playwright's Chromium and ffmpeg."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from src.motion import capture
from src.motion.schemas import VideoRequest
from src.video import scene_plan, themes

EXAMPLES = Path(themes.FOLDER) / "examples"
SIZES = {"16:9": (960, 540), "9:16": (540, 960), "1:1": (720, 720)}


def examples() -> dict[str, dict]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(EXAMPLES.glob("*.json"))}


def request(example: dict, theme: str, stills: bool) -> VideoRequest:
    width, height = SIZES[example["aspect_ratio"]]
    seconds = float(example["seconds"])
    return VideoRequest(
        html=scene_plan.page(example["plan"], seconds), width=width, height=height, fps=24, seconds=seconds,
        theme=theme, times=[n + 0.5 for n in range(int(seconds))] if stills else None,
    )


async def run(out: Path, stills: bool, only: list[str] | None, chosen: list[str]) -> int:
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for name, example in examples().items():
        if only and name not in only:
            continue
        if wrong := scene_plan.problems(example["plan"], float(example["seconds"])):
            print(f"{name}: {wrong}")
            failed += 1
            continue
        for theme in chosen:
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
