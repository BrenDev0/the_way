import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.sqlalchemy.models import Base, IDMixin, TimestampMixin


class BrandKitRow(Base, IDMixin, TimestampMixin):
    __tablename__ = "brand_kits"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    background: Mapped[str] = mapped_column(String(7), nullable=False)
    text: Mapped[str] = mapped_column(String(7), nullable=False)
    accent: Mapped[str] = mapped_column(String(7), nullable=False)
    font: Mapped[str] = mapped_column(String(8), nullable=False)
    look: Mapped[str] = mapped_column(String(8), nullable=False)
    voice: Mapped[str] = mapped_column(String(600), nullable=False, default="")
    cta: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    logo_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
