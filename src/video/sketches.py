"""Storyboard sketches for a generated video: one quick picture per shot from a text model on
fal (FLUX schnell, about US$0.003 a picture), so the user approves what each shot looks like
before any paid clip is made. Same queue as the video and music models."""

import asyncio
import time
from collections.abc import Awaitable, Callable

import httpx

from . import config


class SketchError(Exception):
    pass


# fal's preset sizes; the closest one to each video shape
SIZES = {
    "16:9": "landscape_16_9", "21:9": "landscape_16_9", "4:3": "landscape_4_3",
    "9:16": "portrait_16_9", "3:4": "portrait_4_3", "1:1": "square_hd",
}


async def make(
    secret: str,
    prompts: list[str],
    aspect_ratio: str,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> list[bytes]:
    """One picture per prompt, in order."""
    headers = {"Authorization": f"Key {secret}"}
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=config.REQUEST_TIMEOUT_SECONDS) as http:
        jobs = []
        for prompt in prompts:
            body = {"prompt": prompt, "image_size": SIZES.get(aspect_ratio, "landscape_16_9"), "num_images": 1}
            job = (await _send(http, "POST", f"{config.QUEUE_URL}/{config.SKETCH_ENDPOINT}", headers, body)).json()
            if not job.get("status_url") or not job.get("response_url"):
                raise SketchError(f"fal did not start a sketch: {str(job)[:300]}")
            jobs.append(job)
        pictures = []
        for job in jobs:
            while (await _send(http, "GET", job["status_url"], headers)).json().get("status") != "COMPLETED":
                if should_stop is not None and await should_stop():
                    raise SketchError("the user stopped the work, so the sketches were not made")
                if time.monotonic() - started > config.SKETCH_TIMEOUT_SECONDS:
                    raise SketchError("the sketches took too long and were abandoned")
                await asyncio.sleep(config.SKETCH_POLL_SECONDS)
            result = (await _send(http, "GET", job["response_url"], headers)).json()
            images = result.get("images") or []
            if not images or not images[0].get("url"):
                raise SketchError(f"no sketch came back: {str(result)[:300]}")
            pictures.append((await _send(http, "GET", images[0]["url"], None)).content)
    return pictures


async def _send(
    http: httpx.AsyncClient, method: str, url: str, headers: dict | None, body: dict | None = None
) -> httpx.Response:
    try:
        response = await http.request(method, url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise SketchError(f"fal could not be reached: {exc}") from exc
    if response.status_code in (401, 403):
        raise SketchError("the fal key was rejected or the account is locked -- an admin needs to check it")
    if response.is_error:
        raise SketchError(f"fal answered {response.status_code}: {response.text[:300]}")
    return response
