"""fal.ai's queue API, on the organization's fal key.

A job is submitted, polled until done, and its result read; source files go to fal's CDN
first, since the endpoints take inputs as URLs. The same steps the video tools take
(src/video/tools.py), as a client of its own for the canvas -- the video tools can move onto
it once they settle.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

QUEUE_URL = "https://queue.fal.run"
# the key buys a short-lived upload token, and the file is posted with it to the base_url
# the token names
UPLOAD_TOKEN_URL = "https://rest.fal.ai/storage/auth/token?storage_type=fal-cdn-v3"

REQUEST_TIMEOUT_SECONDS = 120.0
POLL_SECONDS = 3.0


class FalError(Exception):
    """fal refused, failed or could not be reached; the message is fit to show."""


class FalStopped(Exception):
    """The job was abandoned: someone pressed Stop, or it ran out of time."""


class FalClient:
    def __init__(self, key: str, http: httpx.AsyncClient | None = None) -> None:
        self._headers = {"Authorization": f"Key {key}"}
        self._http = http or httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS)
        self._owned = http is None

    async def __aenter__(self) -> "FalClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owned:
            await self._http.aclose()

    async def _send(self, method: str, url: str, body: dict | None = None, signed: bool = True) -> httpx.Response:
        try:
            response = await self._http.request(method, url, json=body, headers=self._headers if signed else None)
        except httpx.HTTPError as exc:
            raise FalError(f"fal could not be reached: {exc}") from exc
        if response.is_error:
            raise FalError(reason(response))
        return response

    async def upload(self, name: str, data: bytes, content_type: str) -> str:
        """Puts a file on fal's CDN and returns its URL."""
        token = (await self._send("POST", UPLOAD_TOKEN_URL, {})).json()
        try:
            stored = await self._http.post(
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
            raise FalError(f"the file could not be uploaded to fal: {exc}") from exc
        if stored.is_error:
            raise FalError(f"the file could not be uploaded to fal: {reason(stored)}")
        return str(stored.json()["access_url"])

    async def run(
        self,
        endpoint: str,
        body: dict[str, Any],
        timeout_seconds: float,
        should_stop: Callable[[], Awaitable[bool]] | None = None,
        on_submitted: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Submits the job, waits for it, and returns its result. `on_submitted` gets the job
        as soon as fal has it, to be kept: a worker that stops can then hand it to another,
        which collects the result with wait() instead of paying for it again."""
        job = await self.submit(endpoint, body, timeout_seconds)
        if on_submitted is not None:
            await on_submitted(job)
        return await self.wait(job, should_stop)

    async def submit(self, endpoint: str, body: dict[str, Any], timeout_seconds: float) -> dict[str, Any]:
        """Puts the job in fal's queue: what wait() needs to follow it, from any process."""
        answer = (await self._send("POST", f"{QUEUE_URL}/{endpoint}", body)).json()
        status_url, response_url = answer.get("status_url"), answer.get("response_url")
        if not status_url or not response_url:
            raise FalError(f"fal did not start a job: {str(answer)[:300]}")
        return {
            "endpoint": endpoint,
            "request_id": str(answer.get("request_id") or status_url),
            "status_url": status_url,
            "response_url": response_url,
            "cancel_url": answer.get("cancel_url"),
            # wall-clock, so the time limit holds across a hand-over between workers
            "submitted_at": time.time(),
            "timeout_seconds": timeout_seconds,
        }

    async def wait(
        self, job: dict[str, Any], should_stop: Callable[[], Awaitable[bool]] | None = None
    ) -> dict[str, Any]:
        """Polls a submitted job until it is done and returns its result. Raises FalStopped
        when it is abandoned, after asking fal to cancel it.

        A worker going down (the task cancelled) leaves the job running on fal: the node
        keeps it, and the worker that takes the node over collects the result."""
        timeout = float(job["timeout_seconds"])
        while True:
            status = (await self._send("GET", job["status_url"])).json().get("status")
            if status == "COMPLETED":
                break
            if should_stop is not None and await should_stop():
                await self._cancel(job)
                raise FalStopped("stopped")
            if time.time() - float(job["submitted_at"]) >= timeout:
                await self._cancel(job)
                raise FalStopped(f"still not done after {timeout / 60:.0f} minutes")
            await asyncio.sleep(POLL_SECONDS)
        logger.info(
            "fal job done: endpoint=%s seconds=%.0f", job["endpoint"], time.time() - float(job["submitted_at"])
        )
        # a job that failed on fal's side answers here with its error
        result: dict[str, Any] = (await self._send("GET", job["response_url"])).json()
        return result

    async def download(self, url: str) -> bytes:
        return (await self._send("GET", url, signed=False)).content

    async def _cancel(self, job: dict) -> None:
        """Best effort: fal only cancels a job still in its queue; one already being made runs
        to its end, and is billed."""
        url = job.get("cancel_url") or f"{str(job['status_url']).removesuffix('/status')}/cancel"
        try:
            await self._send("PUT", url)
        except FalError as exc:
            logger.info("fal did not cancel the job: %s", exc)


def reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    detail = str(body.get("detail", body) if isinstance(body, dict) else response.text)[:300]
    if response.status_code in (401, 403):
        return f"the fal key was rejected or the account is locked ({detail})"
    if response.status_code == 422:
        # usually the content policy, or an input the model could not use
        return f"fal refused the request: {detail}"
    if response.status_code == 429:
        return "fal's rate limit or the account's balance was hit"
    return f"fal answered {response.status_code}: {detail}"
