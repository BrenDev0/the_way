"""The motion service: a scene page in, an mp4 out, through a real Chromium and ffmpeg.

It runs agent-written JavaScript, so it has its own container with none of the app's secrets
and a network with no way out. Only the API and worker reach it. Run with one uvicorn worker;
concurrency is limited inside it (config.MAX_CONCURRENT).
"""

import asyncio
import hmac
import logging

from fastapi import Depends, FastAPI, Header, HTTPException, Response

from . import capture, config
from .page import SceneError
from .schemas import FRAMES_HEADER, VideoRequest

logger = logging.getLogger(__name__)

app = FastAPI(title="the-way motion", docs_url=None, redoc_url=None)
slots = asyncio.Semaphore(config.MAX_CONCURRENT)


def caller(x_motion_secret: str = Header(default="")) -> None:
    if not config.SHARED_SECRET:
        raise HTTPException(503, "MOTION_SHARED_SECRET is not set; refusing to render")
    if not hmac.compare_digest(x_motion_secret.encode(), config.SHARED_SECRET.encode()):
        raise HTTPException(401, "Wrong or missing X-Motion-Secret")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/video", dependencies=[Depends(caller)])
async def video(request: VideoRequest) -> Response:
    async with slots:
        try:
            content, frames = await asyncio.wait_for(capture.render(request), timeout=config.TIMEOUT_SECONDS)
        except TimeoutError:
            raise HTTPException(504, "The scene took too long to render and was stopped") from None
        except SceneError as exc:
            raise HTTPException(422, str(exc)) from None
        except Exception as exc:
            logger.exception("motion render failed")
            raise HTTPException(500, f"Could not render the scene: {type(exc).__name__}") from None
    return Response(content, media_type="video/mp4", headers={FRAMES_HEADER: str(frames)})
