from collections.abc import Awaitable, Callable
from uuid import UUID

from .domain import BrandKit

GetBrandKitFn = Callable[[UUID], Awaitable[BrandKit | None]]
SaveBrandKitFn = Callable[[BrandKit], Awaitable[BrandKit]]
