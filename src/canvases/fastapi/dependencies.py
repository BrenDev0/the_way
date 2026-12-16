from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.fastapi import dependencies as auth_dependencies
from src.core.events.ports import EventStream
from src.fastapi import dependencies as api_dependencies
from src.users.domain import Role, User

from ..ports import CanvasStore
from ..sqlalchemy.store import SqlCanvasStore

Session = Annotated[AsyncSession, Depends(api_dependencies.get_db_session)]

# any member of an organization may have canvases of their own
CurrentUser = Annotated[
    User,
    Depends(auth_dependencies.require_role(Role.OWNER, Role.ADMIN, Role.MEMBER)),
]
Events = Annotated[EventStream, Depends(api_dependencies.get_event_stream)]


def provide_canvas_store(session: Session) -> CanvasStore:
    return SqlCanvasStore(session)


Store = Annotated[CanvasStore, Depends(provide_canvas_store)]
