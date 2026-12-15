from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.brand_kits.domain import BrandKit

from .models import BrandKitRow

FIELDS = ("name", "background", "text", "accent", "font", "look", "voice", "cta", "logo_path")


def _domain(row: BrandKitRow) -> BrandKit:
    return BrandKit(
        organization_id=row.organization_id, updated_at=row.updated_at, **{field: getattr(row, field) for field in FIELDS}
    )


async def get(session: AsyncSession, organization_id: UUID) -> BrandKit | None:
    row = (await session.execute(select(BrandKitRow).where(BrandKitRow.organization_id == organization_id))).scalar_one_or_none()
    return _domain(row) if row else None


async def save(session: AsyncSession, kit: BrandKit) -> BrandKit:
    row = (await session.execute(select(BrandKitRow).where(BrandKitRow.organization_id == kit.organization_id))).scalar_one_or_none()
    if row is None:
        row = BrandKitRow(organization_id=kit.organization_id)
        session.add(row)
    for field in FIELDS:
        setattr(row, field, getattr(kit, field))
    await session.flush()
    await session.refresh(row)
    return _domain(row)
