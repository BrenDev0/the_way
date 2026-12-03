from typing import Any

from langchain_core.language_models import BaseChatModel

from .spec import ModelSpec

PROVIDER = "openai"

# A 429 or a dropped connection is retried this many times, with the SDK's backoff and the
# retry-after OpenAI sends, before the run itself has to wait it out (the library default is 2).
MAX_RETRIES = 5

MODELS = (
    ModelSpec("gpt-5.4", PROVIDER),
    ModelSpec("gpt-5.4-mini", PROVIDER),
    ModelSpec("gpt-5.4-nano", PROVIDER),
    ModelSpec("gpt-5.2", PROVIDER),
    ModelSpec("gpt-5.1", PROVIDER),
    ModelSpec("gpt-5", PROVIDER),
    ModelSpec("gpt-5-mini", PROVIDER),
    ModelSpec("gpt-5-nano", PROVIDER),
    ModelSpec("gpt-4.1", PROVIDER, accepts_temperature=True),
    ModelSpec("gpt-4.1-mini", PROVIDER, accepts_temperature=True),
    ModelSpec("gpt-4.1-nano", PROVIDER, accepts_temperature=True),
    ModelSpec("gpt-4o", PROVIDER, accepts_temperature=True),
    ModelSpec("gpt-4o-mini", PROVIDER, accepts_temperature=True),
    ModelSpec("o4-mini", PROVIDER),
    ModelSpec("o3", PROVIDER),
    ModelSpec("o3-mini", PROVIDER),
)

CATALOG = {spec.name: spec for spec in MODELS}


def build(spec: ModelSpec, temperature: float, api_key: str) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    # without stream_usage a streamed reply carries no token counts at all
    kwargs: dict[str, Any] = {
        "model": spec.name, "api_key": api_key, "stream_usage": True, "max_retries": MAX_RETRIES,
    }
    if spec.accepts_temperature:
        kwargs["temperature"] = temperature

    return ChatOpenAI(**kwargs)
