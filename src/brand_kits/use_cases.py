import re

from src.core.exceptions import AuthorizationError, ValidationError
from src.users.domain import Role, User
from src.video.motion_plan import contrast

from . import config
from .domain import BrandKit
from .ports import SaveBrandKitFn

EDITORS = frozenset({Role.OWNER, Role.ADMIN})
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _colour(label: str, value: str) -> str:
    value = value.strip()
    if not _HEX.match(value):
        raise ValidationError(f"{label} must be a colour like #0f3d3e", code="brand_kit_colour")
    return value.lower()


def checked(kit: BrandKit) -> BrandKit:
    """The kit tidied, or the reason it cannot be used for a video."""
    name = kit.name.strip()
    if not name:
        raise ValidationError("The brand needs its name, written as it appears on its posts", code="brand_kit_name")
    background = _colour("The background colour", kit.background)
    text = _colour("The text colour", kit.text)
    accent = _colour("The accent colour", kit.accent)
    if contrast(text, background) < config.MIN_CONTRAST:
        raise ValidationError(
            "The text colour cannot be read on the background colour: pick colours that stand out from each other",
            code="brand_kit_contrast",
        )
    if kit.font not in config.FONTS or kit.look not in config.LOOKS:
        raise ValidationError("The font or the look is not one of the choices", code="brand_kit_choice")
    logo = (kit.logo_path or "").strip().strip("/") or None
    return BrandKit(
        organization_id=kit.organization_id, name=name, background=background, text=text, accent=accent,
        font=kit.font, look=kit.look, voice=kit.voice.strip(), cta=kit.cta.strip(), logo_path=logo,
    )


async def save(user: User, kit: BrandKit, save_brand_kit_fn: SaveBrandKitFn) -> BrandKit:
    if user.role not in EDITORS:
        raise AuthorizationError("Only owners and admins can change the organization's brand", code="brand_kit_read_only")
    return await save_brand_kit_fn(checked(kit))
