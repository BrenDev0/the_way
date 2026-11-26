"""The words of a voiceover, spoken by OpenAI's text-to-speech on the organization's key."""

import openai
from openai import AsyncOpenAI

from . import config


class SpeechError(Exception):
    pass


def _reason(exc: openai.APIError) -> str:
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return "the OpenAI key was rejected -- tell the user an admin needs to issue a new one"
    if isinstance(exc, openai.BadRequestError):
        return f"OpenAI refused the request: {exc.message}"
    if isinstance(exc, openai.RateLimitError):
        return "OpenAI's rate limit or the account's quota was hit"
    return f"{type(exc).__name__}: {exc.message}"


async def speak(client: AsyncOpenAI, text: str, voice: str, speed: float, delivery: str | None) -> bytes:
    extra = {"instructions": delivery} if delivery else {}
    try:
        response = await client.audio.speech.create(
            model=config.VOICEOVER_MODEL,
            voice=voice,  # type: ignore[arg-type]
            input=text,
            speed=speed,
            response_format="mp3",
            **extra,  # type: ignore[arg-type]
        )
    except openai.APIError as exc:
        raise SpeechError(_reason(exc)) from exc
    return response.content
