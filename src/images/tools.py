"""Image generation and editing, saved into the user's projects: OpenAI's GPT Image 2.5 on
the organization's OpenAI key, and Google's Nano Banana models on its fal key. Only the
models it has a key for are offered.

Every call is approved by the user -- in a background task too, which suspends until they
answer (Tool.always_ask) -- and whoever approves picks the model (Tool.choices).
"""

import asyncio
import base64
import io
from pathlib import PurePosixPath
from typing import Any

import openai
from openai import AsyncOpenAI

from src.api_keys.domain import Provider
from src.assistants.context import ToolContext
from src.canvases import models as fal_models
from src.core.fal.client import FalClient, FalError, FalStopped
from src.core.tools.domain import Tool

from . import config
from .tool_schemas import EditImage, GenerateImages

NO_KEY = (
    "Image generation needs an OpenAI or fal key, and none has been set up for this organization. "
    "Tell them Xplorers sets keys up for their organization; do not try again."
)
NO_MASK = "A mask only works with the GPT Image models: pick Flare or Sunburst, or leave the mask out."
NOT_TRANSPARENT = " (Nano Banana cannot make a transparent background: these are opaque)"

CONTENT_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
LABELS = {
    config.FLARE: "Flare",
    config.SUNBURST: "Sunburst",
    **{key: fal_models.IMAGE_MODELS[key].label for key in config.FAL_MODELS},
}


def available(context: ToolContext) -> bool:
    return str(Provider.OPENAI) in context.credentials or str(Provider.FAL) in context.credentials


def offered(context: ToolContext) -> tuple[str, ...]:
    """The models this organization has a key for, the default first."""
    models = (config.OPENAI_MODELS if str(Provider.OPENAI) in context.credentials else ()) + (
        config.FAL_MODELS if str(Provider.FAL) in context.credentials else ()
    )
    return models


def can_edit(model: str) -> bool:
    return model in config.OPENAI_MODELS or fal_models.IMAGE_MODELS[model].edit is not None


def _fal_body(prompt: str, model: str, size: Any, quality: Any, image_format: str, count: int) -> dict[str, Any]:
    body: dict[str, Any] = {"prompt": prompt, "num_images": count, "output_format": image_format}
    aspect = config.FAL_ASPECTS.get(str(size))
    if aspect:
        body["aspect_ratio"] = aspect
    if fal_models.IMAGE_MODELS[model].takes_resolution:
        body["resolution"] = config.FAL_RESOLUTIONS.get(str(quality), "1K")
    return body


def _option(value: Any, allowed: tuple[str, ...], fallback: str) -> str:
    return value if value in allowed else fallback


def _format_of(path: str, requested: Any) -> str:
    suffix = PurePosixPath(path).suffix.lower().lstrip(".")
    suffix = "jpeg" if suffix == "jpg" else suffix
    return _option(requested, config.FORMATS, suffix if suffix in config.FORMATS else "png")


def _describe_generate(project: str, images: list[dict[str, Any]], model: str = config.DEFAULT_MODEL) -> str:
    count = len(images)
    paths = ", ".join(str(image.get("output_path", "?")) for image in images)
    return f"generate {count} image{'' if count == 1 else 's'} into {project}: {paths}"


def _preview_generate(project: str, images: list[dict[str, Any]], model: str = config.DEFAULT_MODEL) -> str:
    lines = []
    for number, image in enumerate(images, 1):
        lines.append(
            f"{number}. {image.get('output_path', '?')} -- {image.get('size', 'auto')}, "
            f"quality {image.get('quality', 'auto')}"
            + (", transparent" if image.get("background") == "transparent" else "")
        )
        lines.append(f"   {image.get('prompt', '')}")
    return "\n".join(lines)


def _describe_edit(project: str, source_paths: list[str], output_paths: list[str], **_: Any) -> str:
    return (
        f"edit {', '.join(source_paths)} into {len(output_paths)} image"
        f"{'' if len(output_paths) == 1 else 's'} in {project}"
    )


def _preview_edit(project: str, source_paths: list[str], prompt: str, output_paths: list[str], **_: Any) -> str:
    return f"From: {', '.join(source_paths)}\nTo: {', '.join(output_paths)}\n\n{prompt}"


def build(context: ToolContext) -> dict[str, Tool]:
    files = context.files
    credential = context.credentials.get(str(Provider.OPENAI))
    fal_credential = context.credentials.get(str(Provider.FAL))
    models = offered(context)
    edit_models = tuple(model for model in models if can_edit(model))

    def client() -> AsyncOpenAI:
        assert credential is not None
        return AsyncOpenAI(api_key=credential.secret, timeout=config.REQUEST_TIMEOUT_SECONDS, max_retries=5)

    async def save(project_name: str, path: str, data: str, image_format: str) -> str:
        target = await files.project(project_name)
        saved = await files.write(
            target, path, base64.b64decode(data), overwrite=True,
            content_type=CONTENT_TYPES[image_format],
        )
        return f"{target.name}/{path.strip('/')} ({saved.size_bytes:,} bytes)"

    async def save_bytes(project_name: str, path: str, data: bytes, image_format: str) -> str:
        return await save(project_name, path, base64.b64encode(data).decode(), image_format)

    def fal() -> FalClient:
        assert fal_credential is not None
        return FalClient(fal_credential.secret)

    async def fal_images(api: FalClient, endpoint: str, body: dict[str, Any]) -> list[bytes]:
        result = await api.run(endpoint, body, config.REQUEST_TIMEOUT_SECONDS)
        urls = [str(picture["url"]) for picture in result.get("images") or [] if picture.get("url")]
        if not urls:
            raise FalError(f"no image came back: {str(result)[:300]}")
        return [await api.download(url) for url in urls]

    async def generate_with_fal(project: str, images: list[dict[str, Any]], model: str) -> str:
        endpoint = fal_models.IMAGE_MODELS[model].text

        async with fal() as api:

            async def one(image: dict[str, Any]) -> str:
                path = str(image.get("output_path", "")).strip("/")
                image_format = _format_of(path, image.get("output_format"))
                body = _fal_body(
                    str(image.get("prompt", "")), model, image.get("size"), image.get("quality"), image_format, 1
                )
                try:
                    made = await fal_images(api, endpoint, body)
                except (FalError, FalStopped) as exc:
                    return f"- {path}: FAILED -- {exc}"
                note = NOT_TRANSPARENT if image.get("background") == "transparent" else ""
                return f"- saved {await save_bytes(project, path, made[0], image_format)}{note}"

            lines = await asyncio.gather(*(one(image) for image in images))
        return f"Generated with {LABELS[model]} ({model}):\n" + "\n".join(lines)

    async def generate_images(
        project: str, images: list[dict[str, Any]], model: str = config.DEFAULT_MODEL
    ) -> str:
        if not models:
            return NO_KEY
        model = _option(model, models, models[0])
        await files.project(project)  # a wrong name fails before anything is paid for
        if model in config.FAL_MODELS:
            return await generate_with_fal(project, images, model)

        async with client() as api:

            async def one(image: dict[str, Any]) -> str:
                path = str(image.get("output_path", "")).strip("/")
                image_format = _format_of(path, image.get("output_format"))
                try:
                    result = await api.images.generate(  # type: ignore[call-overload]
                        model=model,
                        prompt=str(image.get("prompt", "")),
                        size=_option(image.get("size"), config.SIZES, "auto"),
                        quality=_option(image.get("quality"), config.QUALITIES, "auto"),
                        background=_option(image.get("background"), config.BACKGROUNDS, "auto"),
                        output_format=image_format,
                        n=1,
                    )
                    data = result.data[0].b64_json if result.data else None
                    if not data:
                        return f"- {path}: FAILED -- no image came back"
                    return f"- saved {await save(project, path, data, image_format)}"
                except openai.APIError as exc:
                    return f"- {path}: FAILED -- {_reason(exc)}"

            lines = await asyncio.gather(*(one(image) for image in images))
        return f"Generated with {LABELS[model]} ({model}):\n" + "\n".join(lines)

    async def edit_image(
        project: str,
        source_paths: list[str],
        prompt: str,
        output_paths: list[str],
        mask_path: str | None = None,
        size: str = "auto",
        quality: str = "auto",
        background: str = "auto",
        model: str = config.DEFAULT_MODEL,
    ) -> str:
        if not edit_models:
            return NO_KEY
        if model not in edit_models:
            # a model that cannot edit (Nano Banana 2.1) hands the edit to the fal one that can
            fallback = model in config.FAL_MODELS and config.FAL_EDIT_FALLBACK in edit_models
            model = config.FAL_EDIT_FALLBACK if fallback else edit_models[0]
        if mask_path and model in config.FAL_MODELS:
            return NO_MASK
        target = await files.project(project)

        async def load(path: str) -> io.BytesIO:
            # a source may be in another project (project:<name>/<path>); results stay in target
            source, inner = await files.source(target, path)
            _, data = await files.read_bytes(source, inner, limit=config.MAX_REFERENCE_BYTES)
            buffer = io.BytesIO(data)
            # the API picks its decoder off the filename
            buffer.name = PurePosixPath(path).name
            return buffer

        sources = [await load(path) for path in source_paths[: config.MAX_REFERENCE_IMAGES]]
        mask = await load(mask_path) if mask_path else None
        image_format = _format_of(output_paths[0], None)

        if model in config.FAL_MODELS:
            endpoint = fal_models.IMAGE_MODELS[model].edit
            assert endpoint is not None
            body = _fal_body(prompt, model, size, quality, image_format, len(output_paths))
            try:
                async with fal() as fal_api:
                    body["image_urls"] = [
                        await fal_api.upload(PurePosixPath(path).name, source.getvalue(), _content_type(path))
                        for path, source in zip(source_paths, sources, strict=False)
                    ]
                    made = await fal_images(fal_api, endpoint, body)
            except (FalError, FalStopped) as exc:
                return f"Editing failed: {exc}"
            lines = [
                f"- saved {await save_bytes(project, path.strip('/'), data, image_format)}"
                for path, data in zip(output_paths, made, strict=False)
            ]
            if len(made) < len(output_paths):
                lines.append(f"- {len(output_paths) - len(made)} of the requested images did not come back")
            note = NOT_TRANSPARENT if background == "transparent" else ""
            return f"Edited with {LABELS[model]} ({model}){note}:\n" + "\n".join(lines)

        async with client() as api:
            try:
                result = await api.images.edit(  # type: ignore[call-overload]
                    model=model,
                    image=sources,
                    prompt=prompt,
                    n=len(output_paths),
                    size=_option(size, config.SIZES, "auto"),
                    quality=_option(quality, config.QUALITIES, "auto"),
                    background=_option(background, config.BACKGROUNDS, "auto"),
                    output_format=image_format,
                    **({"mask": mask} if mask else {}),
                )
            except openai.APIError as exc:
                return f"Editing failed: {_reason(exc)}"

        lines = []
        for path, image in zip(output_paths, result.data or [], strict=False):
            if image.b64_json:
                lines.append(f"- saved {await save(project, path.strip('/'), image.b64_json, image_format)}")
        missing = len(output_paths) - len(lines)
        if missing:
            lines.append(f"- {missing} of the requested images did not come back")
        return f"Edited with {LABELS[model]} ({model}):\n" + "\n".join(lines)

    return {
        GenerateImages.__name__: Tool(
            schema=GenerateImages,
            handler=generate_images,
            requires_approval=True,
            always_ask=True,
            choices={"model": models},
            describe=_describe_generate,
            preview=_preview_generate,
        ),
        EditImage.__name__: Tool(
            schema=EditImage,
            handler=edit_image,
            requires_approval=True,
            always_ask=True,
            choices={"model": edit_models},
            describe=_describe_edit,
            preview=_preview_edit,
        ),
    }


def _content_type(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower().lstrip(".")
    return {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}.get(suffix, "image/png")


def _reason(exc: openai.APIError) -> str:
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return "the OpenAI key was rejected -- tell the user an admin needs to issue a new one"
    if isinstance(exc, openai.BadRequestError):
        # usually the content policy, or a prompt the model could not use; the model can rephrase
        return f"OpenAI refused the request: {exc.message}"
    if isinstance(exc, openai.RateLimitError):
        return "OpenAI's rate limit or the account's quota was hit"
    return f"{type(exc).__name__}: {exc.message}"
