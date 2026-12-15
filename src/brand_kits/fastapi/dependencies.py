from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.brand_kits.domain import BrandKit
from src.brand_kits.ports import GetBrandKitFn, SaveBrandKitFn
from src.fastapi import dependencies as api_dependencies

from ..sqlalchemy import adapter

Session = Annotated[AsyncSession, Depends(api_dependencies.get_db_session)]


def provide_get_brand_kit_fn(session: Session) -> GetBrandKitFn:
    async def get_brand_kit_fn(organization_id: UUID) -> BrandKit | None:
        return await adapter.get(session, organization_id)

    return get_brand_kit_fn


def provide_save_brand_kit_fn(session: Session) -> SaveBrandKitFn:
    async def save_brand_kit_fn(kit: BrandKit) -> BrandKit:
        return await adapter.save(session, kit)

    return save_brand_kit_fn
