from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass
class BrandKit:
    """How an organization looks and sounds on social media, saved once: every video, image and
    post made for it starts from this instead of from nothing."""

    organization_id: UUID
    name: str
    background: str
    text: str
    accent: str
    font: str
    look: str
    voice: str
    cta: str
    logo_path: str | None
    updated_at: datetime | None = None
