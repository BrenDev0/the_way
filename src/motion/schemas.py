from typing import Literal

from pydantic import BaseModel, Field

from . import config


class VideoRequest(BaseModel):
    html: str = Field(max_length=config.MAX_HTML_BYTES)
    width: int = Field(ge=config.MIN_SIDE, le=config.MAX_SIDE)
    height: int = Field(ge=config.MIN_SIDE, le=config.MAX_SIDE)
    fps: int = Field(default=30, ge=config.MIN_FPS, le=config.MAX_FPS)
    seconds: float = Field(gt=0, le=config.MAX_SECONDS)
    theme: Literal["blocks", "anime", "neon", "brand"] | None = None
    # Only these moments of the scene, one frame each in this order (frame i shows times[i]):
    # the pictures of a storyboard, without rendering the whole clip.
    times: list[float] | None = Field(default=None, min_length=1, max_length=config.MAX_STILLS)


FRAMES_HEADER = "X-Motion-Frames"
