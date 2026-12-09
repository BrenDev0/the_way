"""A scene page stepped one frame at a time and encoded to an H.264 mp4.

The page is hostile: an agent wrote it. Each render gets a browser of its own, a context with
no storage, and a network that answers for nothing but the vendored Three.js. The page owns no
clock: it draws whatever window.renderFrame(seconds) is asked for, so the video is the same
whatever speed the machine renders at.
"""

import asyncio
import tempfile
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Route, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeout

from . import config
from .page import SceneError, library, prepare
from .schemas import VideoRequest


async def _route(route: Route) -> None:
    url = route.request.url
    if (file := library(url)) is not None:
        await route.fulfill(
            body=file.read_bytes(),
            content_type="text/javascript",
            headers={"access-control-allow-origin": "*"},
        )
    elif url.startswith("data:"):
        await route.continue_()
    else:
        await route.abort("blockedbyclient")


async def _frame(page: Page, seconds: float) -> bytes:
    await asyncio.wait_for(
        page.evaluate("async (t) => { await window.renderFrame(t); }", seconds),
        timeout=config.FRAME_TIMEOUT_SECONDS,
    )
    return await page.screenshot(type="jpeg", quality=92)


async def _encode(request: VideoRequest, target: Path) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        config.FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "image2pipe", "-framerate", str(request.fps), "-c:v", "mjpeg", "-i", "-",
        "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,scale=in_range=full:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-movflags", "+faststart", str(target),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )


async def _play(request: VideoRequest, encoder: asyncio.subprocess.Process) -> None:
    assert encoder.stdin is not None
    errors: list[str] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(args=config.CHROMIUM_ARGS)
        try:
            context = await browser.new_context(
                viewport={"width": request.width, "height": request.height},
                service_workers="block",
                accept_downloads=False,
            )
            await context.route("**/*", _route)
            page = await context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            await page.set_content(
                prepare(request.html, request.theme), wait_until="load", timeout=config.SETUP_TIMEOUT_SECONDS * 1000
            )
            try:
                await page.wait_for_function(
                    "typeof window.renderFrame === 'function'", timeout=config.SETUP_TIMEOUT_SECONDS * 1000
                )
                await asyncio.wait_for(
                    page.evaluate("async () => { await (window.sceneReady ?? true); }"),
                    timeout=config.SETUP_TIMEOUT_SECONDS,
                )
            except (TimeoutError, PlaywrightTimeout) as exc:
                raise SceneError(_failure("the page never defined window.renderFrame(seconds)", errors)) from exc
            try:
                for moment in moments(request):
                    encoder.stdin.write(await _frame(page, moment))
                    await encoder.stdin.drain()
            except TimeoutError as exc:
                raise SceneError(
                    _failure(f"window.renderFrame took over {config.FRAME_TIMEOUT_SECONDS}s", errors)
                ) from exc
            except PlaywrightError as exc:
                raise SceneError(_failure(f"the scene failed: {str(exc)[:300]}", errors)) from exc
        finally:
            await browser.close()


def moments(request: VideoRequest) -> list[float]:
    """The second each frame shows: every 1/fps of the clip, or just the moments asked for."""
    if request.times:
        return [min(max(0.0, moment), request.seconds) for moment in request.times]
    return [index / request.fps for index in range(max(1, round(request.seconds * request.fps)))]


async def render(request: VideoRequest) -> tuple[bytes, int]:
    frames = len(moments(request))
    with tempfile.TemporaryDirectory(prefix="motion-") as folder:
        target = Path(folder) / "scene.mp4"
        encoder = await _encode(request, target)
        try:
            await _play(request, encoder)
            assert encoder.stdin is not None
            encoder.stdin.close()
            _, error = await asyncio.wait_for(encoder.communicate(), config.ENCODE_TIMEOUT_SECONDS)
        finally:
            if encoder.returncode is None:
                encoder.kill()
        if encoder.returncode != 0 or not target.exists():
            raise RuntimeError(f"ffmpeg failed: {error.decode(errors='replace')[-300:]}")
        return target.read_bytes(), frames


def _failure(what: str, errors: list[str]) -> str:
    seen = "; ".join(dict.fromkeys(errors))[:600]
    return what + (f". The page reported: {seen}" if seen else "")
