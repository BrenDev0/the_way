from datetime import datetime
from typing import Literal, Self

from pydantic import Field

from src.fastapi.schemas import ApiBaseModel

from .. import config
from ..domain import BrandKit


class BrandKitBody(ApiBaseModel):
    name: str = Field(max_length=config.MAX_NAME_CHARS)
    background: str = Field(max_length=7)
    text: str = Field(max_length=7)
    accent: str = Field(max_length=7)
    font: Literal["sans", "serif", "mono"] = "sans"
    look: Literal["bold", "soft", "clean"] = "bold"
    voice: str = Field(default="", min_length=0, max_length=config.MAX_VOICE_CHARS)
    cta: str = Field(default="", min_length=0, max_length=config.MAX_CTA_CHARS)
    logo_path: str | None = Field(default=None, min_length=0, max_length=config.MAX_LOGO_PATH_CHARS)


class BrandKitResponse(BrandKitBody):
    updated_at: datetime | None = None

    @classmethod
    def from_domain(cls, kit: BrandKit) -> Self:
        return cls(
            name=kit.name, background=kit.background, text=kit.text, accent=kit.accent, font=kit.font,  # type: ignore[arg-type]
            look=kit.look, voice=kit.voice, cta=kit.cta, logo_path=kit.logo_path, updated_at=kit.updated_at,  # type: ignore[arg-type]
        )


class BrandKitEnvelope(ApiBaseModel):
    """The organization's kit, or none yet."""

    kit: BrandKitResponse | None
