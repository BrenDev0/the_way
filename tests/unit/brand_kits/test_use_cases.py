import pytest
from helpers import make_user

from src.brand_kits import use_cases
from src.brand_kits.domain import BrandKit
from src.core.exceptions import AuthorizationError, ValidationError
from src.users.domain import Role


def a_kit(**changes):
    kit = BrandKit(
        organization_id=make_user().organization_id, name="  Clínica Sonrisa ", background="#0F3D3E", text="#F4FBF9",
        accent="#FFB703", font="sans", look="soft", voice=" Cercano ", cta="", logo_path="/Marca/logo.png/",
    )
    for field, value in changes.items():
        setattr(kit, field, value)
    return kit


def test_a_kit_is_tidied_before_it_is_saved():
    kit = use_cases.checked(a_kit())

    assert kit.name == "Clínica Sonrisa" and kit.voice == "Cercano"
    assert kit.background == "#0f3d3e" and kit.logo_path == "Marca/logo.png"


def test_a_blank_logo_means_none():
    assert use_cases.checked(a_kit(logo_path="  ")).logo_path is None


@pytest.mark.parametrize("changes", [{"name": "  "}, {"accent": "orange"}, {"background": "#12345"}, {"font": "comic"}, {"look": "loud"}])
def test_a_kit_that_cannot_be_used_is_refused_with_why(changes):
    with pytest.raises(ValidationError):
        use_cases.checked(a_kit(**changes))


def test_text_that_cannot_be_read_on_its_background_is_refused():
    with pytest.raises(ValidationError, match="cannot be read"):
        use_cases.checked(a_kit(background="#777777", text="#888888"))


async def test_only_owners_and_admins_change_the_brand():
    saved = []

    async def save(kit):
        saved.append(kit)
        return kit

    with pytest.raises(AuthorizationError):
        await use_cases.save(make_user(role=Role.MEMBER), a_kit(), save)
    assert saved == []

    for role in (Role.OWNER, Role.ADMIN):
        await use_cases.save(make_user(role=role), a_kit(), save)
    assert len(saved) == 2
