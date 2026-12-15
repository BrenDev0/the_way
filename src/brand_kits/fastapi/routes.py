from typing import Annotated

from fastapi import APIRouter, Depends

from src.auth.fastapi import dependencies as auth_dependencies
from src.users.domain import User

from .. import use_cases
from ..domain import BrandKit
from ..ports import GetBrandKitFn, SaveBrandKitFn
from . import dependencies
from .schemas import BrandKitBody, BrandKitEnvelope, BrandKitResponse

router = APIRouter(tags=["brand-kit"])

CurrentUser = Annotated[User, Depends(auth_dependencies.get_current_user)]


@router.get("", response_model=BrandKitEnvelope)
async def get_brand_kit_route(
    current_user: CurrentUser,
    get_brand_kit_fn: Annotated[GetBrandKitFn, Depends(dependencies.provide_get_brand_kit_fn)],
) -> BrandKitEnvelope:
    kit = await get_brand_kit_fn(current_user.organization_id)
    return BrandKitEnvelope(kit=BrandKitResponse.from_domain(kit) if kit else None)


@router.put("", response_model=BrandKitEnvelope)
async def save_brand_kit_route(
    payload: BrandKitBody,
    current_user: CurrentUser,
    save_brand_kit_fn: Annotated[SaveBrandKitFn, Depends(dependencies.provide_save_brand_kit_fn)],
) -> BrandKitEnvelope:
    kit = BrandKit(organization_id=current_user.organization_id, **payload.model_dump())
    saved = await use_cases.save(current_user, kit, save_brand_kit_fn)
    return BrandKitEnvelope(kit=BrandKitResponse.from_domain(saved))
