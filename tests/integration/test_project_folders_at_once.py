"""Several of the agent's tool calls run at once on the turn's one session. Two of them
making the same folder must both end up in it -- and the session must carry on: a refused
insert once rolled the whole turn back, and the turn failed."""

import asyncio
from uuid import uuid4

from sqlalchemy import func, select

from src.organizations.domain import OrganizationCreate
from src.organizations.sqlalchemy import adapter as organizations_adapter
from src.projects import paths
from src.projects.domain import ProjectCreate
from src.projects.sqlalchemy import adapter as projects_adapter
from src.projects.sqlalchemy.models import FolderRow
from src.projects.sqlalchemy.store import SqlProjectStore
from src.users.domain import Role, UserCreate
from src.users.sqlalchemy import adapter as users_adapter


async def test_two_calls_making_the_same_folder_at_once_share_it(db_session):
    organization = await organizations_adapter.create(db_session, OrganizationCreate(name="Video Co"))
    owner = await users_adapter.create(
        db_session,
        UserCreate(
            organization_id=organization.id,
            encrypted_email=f"enc::{uuid4()}",
            email_hash=f"dhash::{uuid4()}",
            password_hash="pwhash::secret",
            role=Role.MEMBER,
        ),
    )
    project = await projects_adapter.create_project(
        db_session, ProjectCreate(organization_id=organization.id, owner_id=owner.id, name="canvas")
    )

    async def one_call():
        # each tool call makes its own store, over the turn's one session
        store = SqlProjectStore(db_session)

        async def create(folder):
            # the other calls look in the meantime, as they do when they interleave
            await asyncio.sleep(0)
            return await store.create_folder(folder)

        return await paths.ensure_folder(project, ["refs", "fotos"], store.find_entry, create)

    first, second, third = await asyncio.gather(one_call(), one_call(), one_call())

    assert first == second == third
    # the session carries on, and keeps the folder
    await db_session.commit()
    count = await db_session.scalar(
        select(func.count()).select_from(FolderRow).where(FolderRow.project_id == project.id)
    )
    assert count == 2
