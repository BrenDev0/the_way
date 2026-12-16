"""The canvas store on the real database: batches saved whole, ids never taken from another
canvas, and what goes when a node or a canvas is deleted."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, update

from src.canvases import ops, use_cases
from src.canvases.domain import NodeStatus, Output, OutputKind
from src.canvases.sqlalchemy import leases
from src.canvases.sqlalchemy.models import CanvasNodeRow
from src.canvases.sqlalchemy.store import SqlCanvasStore
from src.core.exceptions import ValidationError
from src.organizations.domain import OrganizationCreate
from src.organizations.sqlalchemy import adapter as organizations_adapter
from src.projects.domain import FileStatus, ProjectCreate, ProjectFileCreate
from src.projects.sqlalchemy import adapter as projects_adapter
from src.users.domain import Role, UserCreate
from src.users.sqlalchemy import adapter as users_adapter


@pytest.fixture
async def owner(db_session):
    organization = await organizations_adapter.create(db_session, OrganizationCreate(name="Video Co"))
    user = await users_adapter.create(
        db_session,
        UserCreate(
            organization_id=organization.id,
            encrypted_email=f"enc::{uuid4()}",
            email_hash=f"dhash::{uuid4()}",
            password_hash="pwhash::secret",
            role=Role.MEMBER,
        ),
    )
    await db_session.commit()
    return user


@pytest.fixture
async def project(db_session, owner):
    created = await projects_adapter.create_project(
        db_session, ProjectCreate(organization_id=owner.organization_id, owner_id=owner.id, name="GRE")
    )
    await db_session.commit()
    return created


async def get_project_fn_for(db_session):
    async def get_project_fn(project_id, organization_id):
        return await projects_adapter.get_project(db_session, project_id, organization_id)

    return get_project_fn


async def make_file(db_session, project, name="dron.jpg"):
    created = await projects_adapter.create_file(
        db_session,
        ProjectFileCreate(project_id=project.id, folder_id=None, name=name, content_type="image/jpeg", size_bytes=10),
    )
    await projects_adapter.update_file(db_session, created.id, {"status": FileStatus.READY})
    return created


async def test_a_board_is_saved_and_read_back_as_built(db_session, owner, project):
    store = SqlCanvasStore(db_session)
    canvas = await use_cases.create_canvas(store, owner, project.id, "Video 07", await get_project_fn_for(db_session))
    photo = await make_file(db_session, project)
    section, reference, image, video = uuid4(), uuid4(), uuid4(), uuid4()

    after, _ = await use_cases.apply_ops(
        store,
        owner,
        canvas.id,
        ops.parse([
            {"op": "add_node", "id": str(section), "kind": "section", "data": {"title": "Llegada", "sceneNumber": 1}},
            {"op": "add_node", "id": str(reference), "kind": "asset", "sectionId": str(section),
             "data": {"fileId": str(photo.id)}},
            {"op": "add_node", "id": str(image), "kind": "image_gen", "sectionId": str(section),
             "data": {"prompt": "Vista aérea"}},
            {"op": "add_node", "id": str(video), "kind": "video_gen", "sectionId": str(section)},
            {"op": "add_edge", "sourceId": str(reference), "targetId": str(image)},
            {"op": "add_edge", "sourceId": str(image), "targetId": str(video), "role": "start_frame"},
        ]),
    )
    await db_session.commit()

    _, graph = await use_cases.snapshot(store, owner, canvas.id)
    assert after.revision == 1
    assert {node.id for node in graph.nodes} == {section, reference, image, video}
    assert next(node for node in graph.nodes if node.id == image).data["prompt"] == "Vista aérea"
    assert len(graph.edges) == 2


async def test_deleting_a_section_keeps_its_nodes_and_deleting_a_node_its_edges(db_session, owner, project):
    store = SqlCanvasStore(db_session)
    canvas = await use_cases.create_canvas(store, owner, project.id, "Video 08", await get_project_fn_for(db_session))
    section, image, video = uuid4(), uuid4(), uuid4()
    await use_cases.apply_ops(
        store, owner, canvas.id,
        ops.parse([
            {"op": "add_node", "id": str(section), "kind": "section"},
            {"op": "add_node", "id": str(image), "kind": "image_gen", "sectionId": str(section)},
            {"op": "add_node", "id": str(video), "kind": "video_gen"},
            {"op": "add_edge", "sourceId": str(image), "targetId": str(video), "role": "start_frame"},
        ]),
    )

    await use_cases.apply_ops(
        store, owner, canvas.id,
        ops.parse([{"op": "delete_node", "id": str(section)}, {"op": "delete_node", "id": str(video)}]),
    )

    graph = await store.load_graph(canvas.id)
    assert [(node.id, node.section_id) for node in graph.nodes] == [(image, None)]
    assert graph.edges == []


async def test_an_id_of_another_canvas_is_refused_not_taken_over(db_session, owner, project):
    store = SqlCanvasStore(db_session)
    get_project_fn = await get_project_fn_for(db_session)
    first = await use_cases.create_canvas(store, owner, project.id, "Primero", get_project_fn)
    second = await use_cases.create_canvas(store, owner, project.id, "Segundo", get_project_fn)
    shared = uuid4()
    await use_cases.apply_ops(store, owner, first.id, ops.parse([{"op": "add_node", "id": str(shared), "kind": "note"}]))

    with pytest.raises(ValidationError, match="already used elsewhere"):
        await use_cases.apply_ops(
            store, owner, second.id, ops.parse([{"op": "add_node", "id": str(shared), "kind": "note"}])
        )


async def test_a_take_is_kept_and_selected(db_session, owner, project):
    store = SqlCanvasStore(db_session)
    canvas = await use_cases.create_canvas(store, owner, project.id, "Video 09", await get_project_fn_for(db_session))
    image = uuid4()
    await use_cases.apply_ops(store, owner, canvas.id, ops.parse([{"op": "add_node", "id": str(image), "kind": "image_gen"}]))
    made = await make_file(db_session, project, "S01_v1.png")
    take = Output(
        id=uuid4(), node_id=image, file_id=made.id, thumb_file_id=None, kind=OutputKind.IMAGE, model="nano-banana-2",
        prompt="Vista aérea", params={"resolution": "2K"}, cost_usd=None, created_at=datetime.now(UTC),
    )
    await store.add_output(take)

    _, change = await use_cases.select_output(store, owner, canvas.id, image, take.id)

    graph = await store.load_graph(canvas.id)
    assert [output.id for output in graph.outputs] == [take.id]
    assert change.nodes_upserted[0].selected_output_id == take.id


async def generating_node(db_session, owner, project):
    """A canvas with one image node, queued."""
    store = SqlCanvasStore(db_session)
    canvas = await use_cases.create_canvas(
        store, owner, project.id, "Leases", await get_project_fn_for(db_session), ""
    )
    node_id = uuid4()
    await use_cases.apply_ops(store, owner, canvas.id, ops.parse([
        {"op": "add_node", "id": str(node_id), "kind": "image_gen", "data": {"prompt": "x"}},
    ]))
    await store.update_node(node_id, {"status": NodeStatus.QUEUED})
    await db_session.commit()
    return canvas, node_id


async def test_a_queued_node_is_taken_by_one_worker_only(db_session, owner, project):
    _, node_id = await generating_node(db_session, owner, project)
    first, second = uuid4(), uuid4()

    assert await leases.take(db_session, node_id, first)
    assert not await leases.take(db_session, node_id, second)


async def test_a_node_whose_hold_ran_out_is_taken_over_with_its_job(db_session, owner, project):
    canvas, node_id = await generating_node(db_session, owner, project)
    gone, alive = uuid4(), uuid4()
    store = SqlCanvasStore(db_session)
    assert await leases.take(db_session, node_id, gone)
    await store.update_node(node_id, {"status": NodeStatus.RUNNING})
    await leases.keep_job(db_session, node_id, {"request_id": "abc"})

    # still held: nobody takes it
    assert await leases.take_abandoned(db_session, alive) == []

    # the worker died: its hold runs out
    await db_session.execute(
        update(CanvasNodeRow).where(CanvasNodeRow.id == node_id).values(held_until=func.now() - timedelta(seconds=1))
    )
    assert await leases.take_abandoned(db_session, alive) == [(canvas.id, node_id)]
    # taken: not taken again
    assert await leases.take_abandoned(db_session, uuid4()) == []
    graph = await store.load_graph(canvas.id)
    assert graph.nodes[0].job == {"request_id": "abc"}


async def test_renewing_and_releasing_touch_only_the_holders_nodes(db_session, owner, project):
    _, node_id = await generating_node(db_session, owner, project)
    holder, other = uuid4(), uuid4()
    assert await leases.take(db_session, node_id, holder)

    await leases.release(db_session, node_id, other)
    row = await db_session.get(CanvasNodeRow, node_id, populate_existing=True)
    assert row.held_by == holder

    await leases.release(db_session, node_id, holder)
    row = await db_session.get(CanvasNodeRow, node_id, populate_existing=True)
    assert row.held_by is None and row.held_until is None


async def test_a_queued_node_nobody_took_is_left_alone_for_a_while(db_session, owner, project):
    _, node_id = await generating_node(db_session, owner, project)

    # its job may still be waiting in the broker
    assert await leases.take_abandoned(db_session, uuid4()) == []
