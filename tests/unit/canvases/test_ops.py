from uuid import UUID, uuid4

import pytest

from src.canvases import ops
from src.canvases.domain import Edge, EdgeRole, Graph, Node, NodeKind
from src.core.exceptions import ValidationError

CANVAS = uuid4()


def node(kind: NodeKind, data: dict | None = None, section_id: UUID | None = None) -> Node:
    return Node(
        id=uuid4(),
        canvas_id=CANVAS,
        kind=kind,
        section_id=section_id,
        x=0,
        y=0,
        w=100,
        h=100,
        data=ops.validate_data(kind, data or {}),
    )


def plan(graph: Graph, *batch: dict):
    return ops.plan(graph, CANVAS, ops.parse(list(batch)))


def test_a_whole_scene_is_built_in_one_batch_each_op_using_the_ones_before():
    section, reference, image, video = uuid4(), uuid4(), uuid4(), uuid4()
    file_id = uuid4()

    change = plan(
        Graph(),
        {"op": "add_node", "id": str(section), "kind": "section", "data": {"title": "Llegada", "sceneNumber": 1}},
        {"op": "add_node", "id": str(reference), "kind": "asset", "sectionId": str(section),
         "data": {"fileId": str(file_id), "name": "dron.jpg"}},
        {"op": "add_node", "id": str(image), "kind": "image_gen", "sectionId": str(section),
         "data": {"prompt": "Vista aérea", "resolution": "2K"}},
        {"op": "add_node", "id": str(video), "kind": "video_gen", "sectionId": str(section)},
        {"op": "add_edge", "sourceId": str(reference), "targetId": str(image)},
        {"op": "add_edge", "sourceId": str(image), "targetId": str(video), "role": "start_frame"},
    )

    assert [n.id for n in change.nodes_upserted] == [section, reference, image, video]
    assert change.nodes_upserted[2].data == {
        "model": "", "prompt": "Vista aérea", "resolution": "2K", "aspect": "16:9", "count": 1,
    }
    # a size the client did not give is the kind's default
    assert (change.nodes_upserted[2].w, change.nodes_upserted[2].h) == ops.DEFAULT_SIZES[NodeKind.IMAGE_GEN]
    assert [(e.source_id, e.target_id, e.role) for e in change.edges_upserted] == [
        (reference, image, EdgeRole.REFERENCE),
        (image, video, EdgeRole.START_FRAME),
    ]


def test_an_update_changes_only_what_it_sends_and_merges_data():
    image = node(NodeKind.IMAGE_GEN, {"prompt": "antes", "resolution": "2K"})

    change = plan(Graph(nodes=[image]), {"op": "update_node", "id": str(image.id), "x": 50, "data": {"prompt": "después"}})

    updated = change.nodes_upserted[0]
    assert (updated.x, updated.y) == (50, 0)
    assert updated.data["prompt"] == "después"
    assert updated.data["resolution"] == "2K"


def test_deleting_a_node_takes_its_connections_and_frees_the_nodes_in_its_section():
    section = node(NodeKind.SECTION)
    reference = node(NodeKind.ASSET, {"fileId": str(uuid4())}, section_id=section.id)
    image = node(NodeKind.IMAGE_GEN, section_id=section.id)
    edge = Edge(id=uuid4(), canvas_id=CANVAS, source_id=reference.id, target_id=image.id, role=EdgeRole.REFERENCE)
    graph = Graph(nodes=[section, reference, image], edges=[edge])

    change = plan(graph, {"op": "delete_node", "id": str(reference.id)}, {"op": "delete_node", "id": str(section.id)})

    assert set(change.nodes_deleted) == {reference.id, section.id}
    assert change.edges_deleted == [edge.id]
    assert [(n.id, n.section_id) for n in change.nodes_upserted] == [(image.id, None)]


def test_a_node_added_and_deleted_in_one_batch_leaves_nothing_behind():
    added = uuid4()

    change = plan(Graph(), {"op": "add_node", "id": str(added), "kind": "note"}, {"op": "delete_node", "id": str(added)})

    assert change.empty()


@pytest.mark.parametrize(
    ("source_kind", "target_kind", "role", "reason"),
    [
        (NodeKind.SECTION, NodeKind.IMAGE_GEN, "reference", "no image or clip"),
        (NodeKind.ASSET, NodeKind.NOTE, "reference", "does not take inputs"),
        (NodeKind.ASSET, NodeKind.IMAGE_GEN, "start_frame", "only a video node"),
        (NodeKind.ASSET, NodeKind.VIDEO_GEN, "reference", "not references"),
    ],
)
def test_connections_only_join_what_can_be_used(source_kind, target_kind, role, reason):
    source = node(source_kind, {"fileId": str(uuid4())} if source_kind == NodeKind.ASSET else None)
    target = node(target_kind)

    with pytest.raises(ValidationError, match=reason):
        plan(
            Graph(nodes=[source, target]),
            {"op": "add_edge", "sourceId": str(source.id), "targetId": str(target.id), "role": role},
        )


def test_the_same_connection_twice_is_refused():
    source, target = node(NodeKind.IMAGE_GEN), node(NodeKind.IMAGE_GEN)
    edge = {"op": "add_edge", "sourceId": str(source.id), "targetId": str(target.id)}

    with pytest.raises(ValidationError, match="already connected"):
        plan(Graph(nodes=[source, target]), edge, edge)


def test_a_section_cannot_end_up_inside_itself():
    block = node(NodeKind.SECTION)
    scene = node(NodeKind.SECTION, section_id=block.id)

    with pytest.raises(ValidationError, match="inside itself"):
        plan(Graph(nodes=[block, scene]), {"op": "update_node", "id": str(block.id), "sectionId": str(scene.id)})


def test_a_node_can_only_sit_in_a_section():
    note, image = node(NodeKind.NOTE), node(NodeKind.IMAGE_GEN)

    with pytest.raises(ValidationError, match="is not a section"):
        plan(Graph(nodes=[note, image]), {"op": "update_node", "id": str(image.id), "sectionId": str(note.id)})


def test_a_failing_op_is_named_and_bad_data_is_explained():
    with pytest.raises(ValidationError, match=r"Edit 2: .*count"):
        plan(
            Graph(),
            {"op": "add_node", "kind": "note"},
            {"op": "add_node", "kind": "image_gen", "data": {"count": 9}},
        )


def test_unknown_ops_and_fields_are_refused_before_anything_runs():
    with pytest.raises(ValidationError, match="canvas edit"):
        ops.parse([{"op": "explode"}])
    with pytest.raises(ValidationError, match="canvas edit"):
        ops.parse([{"op": "add_node", "kind": "note", "colour": "red"}])


def test_a_canvas_has_a_size_limit(monkeypatch):
    monkeypatch.setattr(ops.config, "MAX_NODES_PER_CANVAS", 2)

    with pytest.raises(ValidationError, match="at most 2 nodes"):
        plan(Graph(), *[{"op": "add_node", "kind": "note"}] * 3)


def test_a_video_node_has_one_start_frame():
    first, second, video = node(NodeKind.IMAGE_GEN), node(NodeKind.IMAGE_GEN), node(NodeKind.VIDEO_GEN)

    with pytest.raises(ValidationError, match="already has a start frame"):
        plan(
            Graph(nodes=[first, second, video]),
            {"op": "add_edge", "sourceId": str(first.id), "targetId": str(video.id), "role": "start_frame"},
            {"op": "add_edge", "sourceId": str(second.id), "targetId": str(video.id), "role": "start_frame"},
        )
