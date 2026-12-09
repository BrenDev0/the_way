"""How the API and worker reach the motion service. Imports nothing from Playwright."""

import httpx

from src.motion.config import SECRET_HEADER
from src.motion.schemas import VideoRequest

TIMEOUT = httpx.Timeout(900.0, connect=3.0)


class MotionUnavailable(RuntimeError):
    """Not configured, not reachable, or not answering."""


class MotionFailed(RuntimeError):
    """The service broke on its side (its own 500): the scene is not at fault."""


class HttpMotion:
    def __init__(self, base_url: str, secret: str, transport: httpx.AsyncBaseTransport | None = None):
        self._base_url = base_url.rstrip("/")
        self._secret = secret
        self._transport = transport

    async def video(self, request: VideoRequest) -> bytes:
        try:
            async with httpx.AsyncClient(base_url=self._base_url, timeout=TIMEOUT, transport=self._transport) as client:
                response = await client.post("/video", json=request.model_dump(), headers={SECRET_HEADER: self._secret})
        except httpx.HTTPError as exc:
            raise MotionUnavailable(f"motion service not reachable: {type(exc).__name__}") from exc
        if response.status_code in (401, 502, 503):
            raise MotionUnavailable(f"motion service refused: {response.status_code} {response.text[:200]}")
        if response.status_code == 500:
            raise MotionFailed(f"motion service failed: {response.text[:200]}")
        if response.status_code >= 400:
            detail = response.json().get("detail") if response.headers.get("content-type", "").startswith("application/json") else response.text
            raise ValueError(str(detail)[:600])
        return response.content


class UnavailableMotion:
    async def video(self, request: VideoRequest) -> bytes:
        raise MotionUnavailable("no motion service is configured (MOTION_URL is not set)")


def from_settings() -> HttpMotion | UnavailableMotion:
    from src.core.settings.shared import settings

    if not settings.MOTION_URL or not settings.MOTION_SHARED_SECRET:
        return UnavailableMotion()
    return HttpMotion(settings.MOTION_URL, settings.MOTION_SHARED_SECRET)
