"""A generating node outlives the worker running it: the job is kept on the node, and the
worker that takes the node over collects the result from fal instead of paying again."""

import asyncio
import io
from datetime import timedelta
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select, update

from src.canvases import generation, ops, tasks, use_cases
from src.canvases.domain import NodeStatus
from src.canvases.sqlalchemy import leases
from src.canvases.sqlalchemy.models import CanvasNodeRow, CanvasOutputRow
from src.canvases.sqlalchemy.store import SqlCanvasStore
from src.core.events.memory import InMemoryEventStream
from src.organizations.domain import OrganizationCreate
from src.organizations.sqlalchemy import adapter as organizations_adapter
from src.projects.domain import ProjectCreate
from src.projects.sqlalchemy import adapter as projects_adapter
from src.users.domain import Role, UserCreate
from src.users.sqlalchemy import adapter as users_adapter
from tests.helpers import FakeBucketStore


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 36), (40, 90, 160)).save(out, "PNG")
    return out.getvalue()


class FakeFalClient:
    """fal, as far as the worker sees it. Records every job sent."""

    submitted: list[str] = []
    waited: list[str] = []
    # set by a test to look at the database while the job "runs"
    while_running = None

    def __init__(self, key: str) -> None:
        self.key = key

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def upload(self, name, data, content_type):
        return f"https://cdn.example/{name}"

    async def submit(self, endpoint, body, timeout_seconds):
        FakeFalClient.submitted.append(endpoint)
        return {"request_id": f"new-{len(FakeFalClient.submitted)}", "endpoint": endpoint}

    async def wait(self, job, should_stop=None):
        FakeFalClient.waited.append(job["request_id"])
        if FakeFalClient.while_running is not None:
            await FakeFalClient.while_running()
        return {"images": [{"url": "https://fal/a.png", "content_type": "image/png"}], "usage": {"cost": 0.15}}

    async def download(self, url):
        return png()


@pytest.fixture(autouse=True)
def fake_fal(monkeypatch):
    FakeFalClient.submitted = []
    FakeFalClient.waited = []
    FakeFalClient.while_running = None
    monkeypatch.setattr(tasks, "FalClient", FakeFalClient)

    async def key(*_):
        return "fal-key"

    monkeypatch.setattr(tasks, "_fal_key", key)
    yield
    for task in list(tasks._background):
        task.cancel()


@pytest.fixture
async def node(db_session):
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
        db_session, ProjectCreate(organization_id=organization.id, owner_id=owner.id, name="GRE")
    )
    store = SqlCanvasStore(db_session)

    async def get_project_fn(project_id, organization_id):
        return await projects_adapter.get_project(db_session, project_id, organization_id)

    canvas = await use_cases.create_canvas(store, owner, project.id, "Recovery", get_project_fn, "")
    node_id = uuid4()
    await use_cases.apply_ops(store, owner, canvas.id, ops.parse([
        {"op": "add_node", "id": str(node_id), "kind": "image_gen", "data": {"prompt": "Terraza"}},
    ]))
    await db_session.commit()
    return canvas, node_id


async def row_of(db_session, node_id) -> CanvasNodeRow:
    row = await db_session.get(CanvasNodeRow, node_id, populate_existing=True)
    assert row is not None
    return row


async def takes_of(db_session, node_id) -> list[CanvasOutputRow]:
    return list((await db_session.scalars(select(CanvasOutputRow).where(CanvasOutputRow.node_id == node_id))).all())


async def finish_background() -> None:
    running = [task for task in tasks._background if task.get_name().startswith("canvas-node-")]
    await asyncio.gather(*running)


async def test_a_queued_node_keeps_its_job_while_it_runs_then_lets_go(db_session, node):
    canvas, node_id = node
    await SqlCanvasStore(db_session).update_node(node_id, {"status": NodeStatus.QUEUED})
    await db_session.commit()
    seen: dict = {}

    async def look():
        row = await row_of(db_session, node_id)
        seen.update(job=row.job, held_by=row.held_by, status=row.status)

    FakeFalClient.while_running = look

    await tasks.run_node(canvas.id, node_id, None, FakeBucketStore(), InMemoryEventStream())

    assert seen == {"job": {"request_id": "new-1", "endpoint": "fal-ai/nano-banana-pro"},
                    "held_by": tasks.WORKER, "status": "running"}
    row = await row_of(db_session, node_id)
    assert (row.status, row.job, row.held_by, row.held_until) == ("done", None, None, None)
    assert len(await takes_of(db_session, node_id)) == 1


async def test_a_node_left_running_by_a_dead_worker_is_collected_not_paid_again(db_session, node):
    canvas, node_id = node
    # a worker took it, sent the job to fal, and died
    await db_session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id == node_id)
        .values(
            status="running",
            job={"request_id": "left-behind", "endpoint": "fal-ai/nano-banana-pro"},
            held_by=uuid4(),
            held_until=func.now() - timedelta(seconds=5),
        )
    )
    await db_session.commit()

    assert await tasks.sweep(None, FakeBucketStore(), InMemoryEventStream()) == 1
    await finish_background()

    assert FakeFalClient.submitted == []
    assert FakeFalClient.waited == ["left-behind"]
    row = await row_of(db_session, node_id)
    assert (row.status, row.job, row.held_by) == ("done", None, None)
    takes = await takes_of(db_session, node_id)
    assert [take.params[generation.REQUEST_PARAM] for take in takes] == ["left-behind"]


async def test_a_node_left_before_its_job_was_sent_runs_from_the_start(db_session, node):
    canvas, node_id = node
    await db_session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id == node_id)
        .values(status="running", held_by=uuid4(), held_until=func.now() - timedelta(seconds=5))
    )
    await db_session.commit()

    await tasks.sweep(None, FakeBucketStore(), InMemoryEventStream())
    await finish_background()

    assert FakeFalClient.submitted == ["fal-ai/nano-banana-pro"]
    assert (await row_of(db_session, node_id)).status == "done"


async def test_a_job_collected_twice_is_saved_once(db_session, node):
    canvas, node_id = node
    job = {"request_id": "twice", "endpoint": "fal-ai/nano-banana-pro"}
    for _ in range(2):
        await db_session.execute(
            update(CanvasNodeRow)
            .where(CanvasNodeRow.id == node_id)
            .values(status="running", job=job, held_by=uuid4(), held_until=func.now() - timedelta(seconds=5))
        )
        await db_session.commit()
        await tasks.sweep(None, FakeBucketStore(), InMemoryEventStream())
        await finish_background()

    assert FakeFalClient.waited == ["twice", "twice"]
    assert len(await takes_of(db_session, node_id)) == 1


async def test_a_second_delivery_of_a_held_node_does_nothing(db_session, node):
    canvas, node_id = node
    await SqlCanvasStore(db_session).update_node(node_id, {"status": NodeStatus.QUEUED})
    assert await leases.take(db_session, node_id, uuid4())
    await db_session.commit()

    await tasks.run_node(canvas.id, node_id, None, FakeBucketStore(), InMemoryEventStream())

    assert FakeFalClient.submitted == []
    assert (await row_of(db_session, node_id)).status == "queued"
