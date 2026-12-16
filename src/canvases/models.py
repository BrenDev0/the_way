"""The models a canvas node can generate with, all on fal, and what each costs.

Prices are fal's list prices as of 2026-12-16, used to estimate a batch before it is
paid for. fal's pricing API (GET https://api.fal.ai/v1/models/pricing?endpoint_id=...) is
the source of truth: check there when a price changes. A model whose result reports its
own cost (Nano Banana 2.1's usage.cost) records that instead.
"""

from dataclasses import dataclass
from decimal import Decimal

from src.video import config as video_config


@dataclass(frozen=True)
class ImageModel:
    label: str
    # from a prompt alone
    text: str
    # from a prompt and reference images (image_urls); None when the model cannot take any
    edit: str | None
    # per image at 1K and 2K; 4K is double. None: unknown, read from the result
    price: Decimal | None
    takes_resolution: bool = True


@dataclass(frozen=True)
class VideoModel:
    label: str
    key: str  # in src/video/config.py
    # per second of clip, without and with sound; None: unknown
    price_per_second: Decimal | None
    price_per_second_with_sound: Decimal | None
    # the input that turns the model's own sound on or off, when it has one -- sent always,
    # since Kling 3's is on unless told otherwise
    sound_field: str | None = None


NANO_BANANA_PRO = "nano-banana-pro"
NANO_BANANA_21 = "nano-banana-2.1"
NANO_BANANA = "nano-banana"

IMAGE_MODELS: dict[str, ImageModel] = {
    NANO_BANANA_PRO: ImageModel(
        label="Nano Banana Pro",
        text="fal-ai/nano-banana-pro",
        edit="fal-ai/nano-banana-pro/edit",
        price=Decimal("0.15"),
    ),
    NANO_BANANA_21: ImageModel(
        label="Nano Banana 2.1",
        text="google/nano-banana-2.1",
        # no edit endpoint on fal: a node with references needs another model
        edit=None,
        price=None,
    ),
    NANO_BANANA: ImageModel(
        label="Nano Banana",
        text="fal-ai/nano-banana",
        edit="fal-ai/nano-banana/edit",
        price=Decimal("0.039"),
        takes_resolution=False,
    ),
}
# Takes the team's reference images, at the quality they use now (2K).
DEFAULT_IMAGE_MODEL = NANO_BANANA_PRO

VIDEO_MODELS: dict[str, VideoModel] = {
    video_config.KLING_3: VideoModel(
        label="Kling 3.0",
        key=video_config.KLING_3,
        price_per_second=Decimal("0.112"),
        price_per_second_with_sound=Decimal("0.168"),
        sound_field="generate_audio",
    ),
    video_config.KLING_4: VideoModel(
        label="Kling 4.0", key=video_config.KLING_4, price_per_second=None, price_per_second_with_sound=None
    ),
    video_config.SEEDANCE_25: VideoModel(
        label="Seedance 2.5", key=video_config.SEEDANCE_25, price_per_second=None, price_per_second_with_sound=None
    ),
}
# What the team uses today.
DEFAULT_VIDEO_MODEL = video_config.KLING_3

IMAGE_TIMEOUT_SECONDS = 5 * 60
VIDEO_TIMEOUT_SECONDS = 30 * 60


def image_model(key: str) -> tuple[str, ImageModel]:
    chosen = key or DEFAULT_IMAGE_MODEL
    if chosen not in IMAGE_MODELS:
        raise KeyError(f"unknown image model '{key}' -- one of {', '.join(IMAGE_MODELS)}")
    return chosen, IMAGE_MODELS[chosen]


def video_model(key: str) -> tuple[str, VideoModel]:
    chosen = key or DEFAULT_VIDEO_MODEL
    if chosen not in VIDEO_MODELS:
        raise KeyError(f"unknown video model '{key}' -- one of {', '.join(VIDEO_MODELS)}")
    return chosen, VIDEO_MODELS[chosen]


def image_cost(model: ImageModel, resolution: str, count: int) -> Decimal | None:
    if model.price is None:
        return None
    each = model.price * (2 if resolution == "4K" and model.takes_resolution else 1)
    return each * count


def video_cost(model: VideoModel, seconds: int, sound: bool) -> Decimal | None:
    rate = model.price_per_second_with_sound if sound and model.sound_field else model.price_per_second
    return rate * seconds if rate is not None else None
