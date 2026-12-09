"""Background music made to measure on fal: an instrumental of a clip's length from a
description. The same queue as the video models -- submitted, polled until done, downloaded."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import httpx

from . import config

logger = logging.getLogger(__name__)


class MusicError(Exception):
    pass


async def make(
    secret: str,
    prompt: str,
    seconds: float,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> bytes:
    """An instrumental track at least `seconds` long, as MP3 bytes."""
    headers = {"Authorization": f"Key {secret}"}
    body = {
        "prompt": prompt,
        "negative_prompt": config.MUSIC_NEGATIVE_PROMPT,
        # a little longer than the clip, so the fade-out is music and not the track's own ending
        "duration": min(config.MUSIC_MAX_SECONDS, max(5.0, round(seconds + 2, 1))),
        "output_format": "mp3",
    }
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=config.REQUEST_TIMEOUT_SECONDS) as http:
        job = (await _send(http, "POST", f"{config.QUEUE_URL}/{config.MUSIC_ENDPOINT}", headers, body)).json()
        status_url, response_url = job.get("status_url"), job.get("response_url")
        if not status_url or not response_url:
            raise MusicError(f"fal did not start the music: {str(job)[:300]}")
        while True:
            status = (await _send(http, "GET", status_url, headers)).json().get("status")
            if status == "COMPLETED":
                break
            if should_stop is not None and await should_stop():
                raise MusicError("the user stopped the work, so the music was not made")
            if time.monotonic() - started > config.TIMEOUT_SECONDS:
                raise MusicError("the music took too long and was abandoned")
            await asyncio.sleep(config.POLL_SECONDS)
        result = (await _send(http, "GET", response_url, headers)).json()
        url = (result.get("audio") or {}).get("url")
        if not url:
            raise MusicError(f"no music came back: {str(result)[:300]}")
        track = (await _send(http, "GET", url, None)).content
    logger.info("Music made in %.0fs: %s bytes", time.monotonic() - started, f"{len(track):,}")
    return track


async def _send(
    http: httpx.AsyncClient, method: str, url: str, headers: dict | None, body: dict | None = None
) -> httpx.Response:
    try:
        response = await http.request(method, url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise MusicError(f"fal could not be reached: {exc}") from exc
    if response.status_code in (401, 403):
        raise MusicError("the fal key was rejected or the account is locked -- an admin needs to check it")
    if response.status_code == 422:
        raise MusicError(f"fal refused the music request: {response.text[:300]}")
    if response.is_error:
        raise MusicError(f"fal answered {response.status_code}: {response.text[:300]}")
    return response
