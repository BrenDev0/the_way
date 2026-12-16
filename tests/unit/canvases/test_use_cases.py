from uuid import uuid4

import pytest

from src.canvases import ops, use_cases
from src.canvases.domain import Canvas, Output, OutputKind
from src.core.exceptions import NotFoundError, ValidationError
from src.users.domain import User
from tests.unit.canvases.memory import (
    NOW,
    MemoryCanvasStore,
    make_user,
    project_lookup,
    project_of,
)


@pytest.fixture
def store() -> MemoryCanvasStore:
    return MemoryCanvasStore()


async def new_canvas(store: MemoryCanvasStore, user: User) -> Canvas:
    project = project_of(user)
    return await use_cases.create_canvas(store, user, project.id, "  Video 07  ", project_lookup(project))


async def test_a_canvas_goes_in_a_project_of_the_users_own(store):
    user = make_user()

    canvas = await new_canvas(store, user)

    assert canvas.title == "Video 07"
    assert canvas.owner_id == user.id


async def test_a_canvas_cannot_be_made_in_someone_elses_project(store):
    user, other = make_user(), make_user()
    theirs = project_of(other)

    with pytest.raises(NotFoundError):
        await use_cases.create_canvas(store, user, theirs.id, "Robado", project_lookup(theirs))


async def test_each_change_moves_the_revision_on_by_one_under_the_lock(store):
    user = make_user()
    canvas = await new_canvas(store, user)

    after_first, _ = await use_cases.apply_ops(store, user, canvas.id, ops.parse([{"op": "add_node", "kind": "note"}]))
    after_second, change = await use_cases.update_canvas(store, user, canvas.id, style_prompt="Rubik, azul eléctrico")

    assert (after_first.revision, after_second.revision) == (1, 2)
    assert change.canvas_changed
    assert store.locked == [canvas.id, canvas.id]


async def test_a_batch_that_changes_nothing_keeps_the_revision(store):
    user = make_user()
    canvas = await new_canvas(store, user)
    added = uuid4()

    after, change = await use_cases.apply_ops(
        store, user, canvas.id,
        ops.parse([{"op": "add_node", "id": str(added), "kind": "note"}, {"op": "delete_node", "id": str(added)}]),
    )

    assert change.empty()
    assert after.revision == 0


async def test_only_the_owner_sees_or_changes_a_canvas(store):
    owner, stranger = make_user(), make_user()
    canvas = await new_canvas(store, owner)

    with pytest.raises(NotFoundError):
        await use_cases.snapshot(store, stranger, canvas.id)
    with pytest.raises(NotFoundError):
        await use_cases.apply_ops(store, stranger, canvas.id, ops.parse([{"op": "add_node", "kind": "note"}]))


async def test_an_asset_node_shows_only_a_file_of_the_canvas_project(store):
    user = make_user()
    canvas = await new_canvas(store, user)
    own, foreign = uuid4(), uuid4()
    store.files[canvas.project_id] = {own}

    await use_cases.apply_ops(
        store, user, canvas.id, ops.parse([{"op": "add_node", "kind": "asset", "data": {"fileId": str(own)}}])
    )
    with pytest.raises(ValidationError, match="not in this canvas's project"):
        await use_cases.apply_ops(
            store, user, canvas.id, ops.parse([{"op": "add_node", "kind": "asset", "data": {"fileId": str(foreign)}}])
        )


async def test_a_take_is_selected_only_on_its_own_node(store):
    user = make_user()
    canvas = await new_canvas(store, user)
    image, other = uuid4(), uuid4()
    await use_cases.apply_ops(
        store, user, canvas.id,
        ops.parse([
            {"op": "add_node", "id": str(image), "kind": "image_gen"},
            {"op": "add_node", "id": str(other), "kind": "image_gen"},
        ]),
    )
    take = Output(id=uuid4(), node_id=image, file_id=uuid4(), thumb_file_id=None, kind=OutputKind.IMAGE,
                  model="m", prompt="p", params={}, cost_usd=None, created_at=NOW)
    await store.add_output(take)

    after, change = await use_cases.select_output(store, user, canvas.id, image, take.id)

    assert change.nodes_upserted[0].selected_output_id == take.id
    assert after.revision == 2
    with pytest.raises(NotFoundError):
        await use_cases.select_output(store, user, canvas.id, other, take.id)
