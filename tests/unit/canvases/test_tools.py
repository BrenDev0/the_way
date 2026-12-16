import io
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports
from PIL import Image

from src.assistants.context import ToolContext
from src.canvases import tools as canvas_tools
from src.canvases.domain import EdgeRole, NodeKind, NodeStatus, Output, OutputKind
from src.canvases.ports import CanvasAccess
from src.conversations import tools as conversation_tools
from src.core.exceptions import NotFoundError
from src.core.tools.domain import choices_of
from src.projects.domain import FileStatus, Project, ProjectFile
from tests.unit.canvases.memory import MemoryCanvasStore

NOW = datetime(2026, 12, 16, tzinfo=UTC)


class FakeFiles:
    """The few project-file calls the canvas tools make."""

    def __init__(self, project: Project) -> None:
        self.project_ = project
        self.by_path: dict[str, ProjectFile] = {}
        self.contents: dict[UUID, bytes] = {}

    def add(self, path: str, content_type: str = "image/jpeg") -> ProjectFile:
        made = ProjectFile(
            id=uuid4(), project_id=self.project_.id, folder_id=None, name=path.rsplit("/", 1)[-1],
            content_type=content_type, size_bytes=10, status=FileStatus.READY, uploaded_by=None,
            created_at=NOW, updated_at=NOW,
        )
        self.by_path[path] = made
        return made

    async def projects(self):
        return [self.project_]

    async def project(self, name: str) -> Project:
        if name != self.project_.name:
            raise NotFoundError("Project not found", "project_not_found")
        return self.project_

    async def file(self, project: Project, path: str) -> ProjectFile:
        if path not in self.by_path:
            raise NotFoundError(f"No file at {path}", "file_not_found")
        return self.by_path[path]

    async def bytes_of(self, file_id: UUID):
        data = self.contents.get(file_id)
        return (data, "image/png") if data is not None else None


@dataclass
class Recorder:
    published: list = field(default_factory=list)
    enqueued: list = field(default_factory=list)


@pytest.fixture
def world():
    organization_id, user_id = uuid4(), uuid4()
    project = Project(id=uuid4(), organization_id=organization_id, owner_id=user_id, name="GRE",
                      created_at=NOW, updated_at=NOW)
    store = MemoryCanvasStore()
    files = FakeFiles(project)
    recorder = Recorder()

    @asynccontextmanager
    async def session():
        yield store

    async def publish(canvas, change):
        recorder.published.append(change)

    async def enqueue(canvas_id, node_ids):
        recorder.enqueued.append((canvas_id, node_ids))

    context = ToolContext(
        files=files,  # type: ignore[arg-type]
        ports=make_tool_ports(canvases=CanvasAccess(session=session, publish=publish, enqueue=enqueue)),
        organization_id=organization_id,
        user_id=user_id,
        user_role="member",
        bucket_store=FakeBucketStore(),
        credentials={},
        llm_factory=None,  # type: ignore[arg-type]
    )
    return context, store, files, recorder


def tools_of(context):
    return canvas_tools.build(context)


async def open_board(context, store) -> UUID:
    reply = await tools_of(context)["OpenCanvas"].handler(project="GRE", title="Video 07")
    return UUID(reply.splitlines()[0].removeprefix("CANVAS_ID: "))


def test_the_conversation_has_the_canvas_tools_and_only_generating_asks():
    context = ToolContext(
        files=None,  # type: ignore[arg-type]
        ports=make_tool_ports(canvases=CanvasAccess(session=None, publish=None, enqueue=None)),  # type: ignore[arg-type]
        organization_id=uuid4(), user_id=uuid4(), user_role="member", bucket_store=FakeBucketStore(),
        credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    tools = conversation_tools.build(context, desktop=True)

    assert set(canvas_tools.NAMES) <= set(tools)
    asking = {name for name in canvas_tools.NAMES if tools[name].requires_approval}
    assert asking == {"GenerateCanvasNodes"}
    assert tools["GenerateCanvasNodes"].always_ask


def test_without_a_way_to_publish_there_are_no_canvas_tools():
    context = ToolContext(
        files=None, ports=make_tool_ports(canvases=None), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    assert canvas_tools.build(context) == {}


async def test_opening_a_canvas_twice_opens_the_same_one(world):
    context, store, _, _ = world

    first = await open_board(context, store)
    second = await open_board(context, store)

    assert first == second
    assert len(store.canvases) == 1


async def test_a_script_becomes_rows_with_shared_references_and_start_frames(world):
    context, store, files, recorder = world
    canvas_id = await open_board(context, store)
    drone = files.add("refs/dron-01.jpg")
    files.add("refs/terraza.jpg")
    store.files[files.project_.id] = {file.id for file in files.by_path.values()}

    reply = await tools_of(context)["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[
            {"title": "Llegada", "number": 1, "block": "BLOQUE 01", "shot_type": "DRON", "references": ["refs/dron-01.jpg"],
             "images": [{"prompt": "Aerial arrival"}, {"prompt": "Gate", "references": ["refs/terraza.jpg"]}],
             "video": {"prompt": "Slow push in", "start_from": 1}},
            {"title": "Terraza", "number": 2, "block": "BLOQUE 01", "references": ["refs/dron-01.jpg"],
             "images": [{"prompt": "Terrace"}]},
        ],
    )

    graph = store.graphs[canvas_id]
    kinds = [node.kind for node in graph.nodes]
    assert kinds.count(NodeKind.SECTION) == 3  # the block's heading and two scenes
    # the drone photo is used by both scenes but placed once
    assets = [node for node in graph.nodes if node.kind == NodeKind.ASSET]
    assert sorted(node.data["name"] for node in assets) == ["dron-01.jpg", "terraza.jpg"]
    drone_node = next(node for node in assets if node.data["fileId"] == str(drone.id))
    images = [node for node in graph.nodes if node.kind == NodeKind.IMAGE_GEN]
    gate = next(node for node in images if node.data["prompt"] == "Gate")
    arrival = next(node for node in images if node.data["prompt"] == "Aerial arrival")
    references_of = {
        target: {edge.source_id for edge in graph.edges if edge.target_id == target and edge.role == EdgeRole.REFERENCE}
        for target in (gate.id, arrival.id)
    }
    # an image with references of its own uses only those
    assert drone_node.id not in references_of[gate.id]
    assert references_of[arrival.id] == {drone_node.id}
    video = next(node for node in graph.nodes if node.kind == NodeKind.VIDEO_GEN)
    assert [(edge.source_id, edge.role) for edge in graph.edges if edge.target_id == video.id] == [
        (gate.id, EdgeRole.START_FRAME)
    ]
    assert arrival.data["resolution"] == "2K"
    assert "Added 2 scenes: 3 image nodes, 1 clip nodes, 2 reference images" in reply
    assert len(recorder.published) == 1


async def test_a_reference_outside_the_project_is_named(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)

    with pytest.raises(NotFoundError, match="refs/missing.jpg"):
        await tools_of(context)["BuildScenes"].handler(
            canvas_id=str(canvas_id), scenes=[{"title": "x", "references": ["refs/missing.jpg"]}]
        )


async def test_generating_is_checked_before_asking_then_queued(world):
    context, store, _, recorder = world
    canvas_id = await open_board(context, store)
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id), scenes=[{"title": "Llegada", "images": [{"prompt": "Aerial", "count": 2}]}]
    )
    image = next(node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)
    generate = tools["GenerateCanvasNodes"]
    args = {"canvas_id": str(canvas_id), "node_ids": [str(image.id)]}

    assert await generate.check(**args) is None
    assert generate.preview(**args) == "Generate 1 node."
    reply = await generate.handler(**args)

    assert "1 nodes queued" in reply
    assert recorder.enqueued == [(canvas_id, [image.id])]
    assert next(node for node in store.graphs[canvas_id].nodes if node.id == image.id).status == NodeStatus.QUEUED


async def test_a_batch_that_cannot_run_is_refused_unasked(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)
    tools = tools_of(context)
    await tools["EditCanvas"].handler(canvas_id=str(canvas_id), ops=[{"op": "add_node", "kind": "image_gen"}])
    image = store.graphs[canvas_id].nodes[0]

    refusal = await tools["GenerateCanvasNodes"].check(canvas_id=str(canvas_id), node_ids=[str(image.id)])

    assert "has no prompt" in refusal


async def test_reading_names_every_node_by_scene_with_its_inputs(world):
    context, store, files, _ = world
    canvas_id = await open_board(context, store)
    files.add("refs/dron-01.jpg")
    store.files[files.project_.id] = {file.id for file in files.by_path.values()}
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[{"title": "Llegada", "number": 1, "voice_over": "Bienvenidos", "references": ["refs/dron-01.jpg"],
                 "images": [{"prompt": "Aerial arrival"}]}],
    )

    text = await tools["ReadCanvas"].handler(canvas_id=str(canvas_id))

    assert "[Scene 1] Llegada" in text
    assert "VO: Bienvenidos" in text
    assert "S01 img1" in text and "idle, 0 takes" in text
    assert "<- reference from S01 ref1" in text and "(dron-01.jpg)" in text


async def test_arranging_keeps_connections_and_stacks_rows(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[{"title": "Uno", "images": [{"prompt": "a"}], "video": {"prompt": "v"}},
                {"title": "Dos", "images": [{"prompt": "b"}]}],
    )
    edges_before = list(store.graphs[canvas_id].edges)
    scattered = [{"op": "update_node", "id": str(node.id), "x": 5000, "y": 5000} for node in store.graphs[canvas_id].nodes]
    await tools["EditCanvas"].handler(canvas_id=str(canvas_id), ops=scattered)

    await tools["ArrangeCanvas"].handler(canvas_id=str(canvas_id))

    graph = store.graphs[canvas_id]
    assert graph.edges == edges_before
    sections = sorted((node for node in graph.nodes if node.kind == NodeKind.SECTION), key=lambda node: node.y)
    assert sections[0].y == 0 and sections[1].y > sections[0].y


async def test_a_misspelt_scene_field_is_refused_not_dropped(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)

    with pytest.raises(ValueError, match="voiceOver"):
        await tools_of(context)["BuildScenes"].handler(
            canvas_id=str(canvas_id), scenes=[{"title": "x", "voiceOver": "Hola"}]
        )


async def test_building_the_same_scenes_again_adds_only_the_new_ones(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)
    build = tools_of(context)["BuildScenes"].handler
    scenes = [
        {"title": "Llegada", "number": 1, "images": [{"prompt": "Aerial"}]},
        {"title": "Plaza sin número", "images": [{"prompt": "Plaza"}]},
    ]
    await build(canvas_id=str(canvas_id), scenes=scenes)
    count = len(store.graphs[canvas_id].nodes)

    again = await build(canvas_id=str(canvas_id), scenes=scenes)
    assert again.startswith("Nothing added: all 2 scenes are on the canvas already (S01, 'Plaza sin número')")
    assert len(store.graphs[canvas_id].nodes) == count

    more = await build(
        canvas_id=str(canvas_id),
        scenes=[*scenes, {"title": "Terraza", "number": 2, "images": [{"prompt": "Terraza"}]}],
    )
    assert more.startswith("Added 1 scenes")
    assert "Skipped 2 already on the canvas (S01, 'Plaza sin número')" in more


async def test_every_take_is_numbered_shown_and_can_be_chosen(world):
    context, store, files, recorder = world
    canvas_id = await open_board(context, store)
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id), scenes=[{"title": "Llegada", "number": 1, "images": [{"prompt": "Aerial"}]}]
    )
    image = next(node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)
    picture = io.BytesIO()
    Image.new("RGB", (64, 36), (10, 20, 30)).save(picture, "PNG")
    for minutes in (0, 1):
        take = Output(id=uuid4(), node_id=image.id, file_id=uuid4(), thumb_file_id=None, kind=OutputKind.IMAGE,
                      model="m", prompt="p", params={}, cost_usd=None, created_at=NOW + timedelta(minutes=minutes))
        files.contents[take.file_id] = picture.getvalue()
        await store.add_output(take)

    # nothing chosen yet: the newest is the one shown, as on the board
    text = await tools["ReadCanvas"].handler(canvas_id=str(canvas_id))
    assert "2 takes: v1, v2 (selected)" in text

    looked = await tools["ReadCanvas"].handler(canvas_id=str(canvas_id), look=True)
    assert len(looked.images) == 1

    reply = await tools["SelectCanvasTake"].handler(canvas_id=str(canvas_id), node_id=str(image.id), take=1)
    assert reply == "S01 img1 now shows v1."
    assert "2 takes: v1 (selected), v2" in await tools["ReadCanvas"].handler(canvas_id=str(canvas_id))
    assert recorder.published

    with pytest.raises(NotFoundError, match="has 2 takes"):
        await tools["SelectCanvasTake"].handler(canvas_id=str(canvas_id), node_id=str(image.id), take=3)


async def test_the_approver_picks_the_models_among_those_the_batch_can_run_on(world):
    context, store, files, recorder = world
    canvas_id = await open_board(context, store)
    files.add("refs/dron-01.jpg")
    store.files[files.project_.id] = {file.id for file in files.by_path.values()}
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[{"title": "Llegada", "references": ["refs/dron-01.jpg"], "images": [{"prompt": "Aerial"}]}],
    )
    image = next(node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)
    generate = tools["GenerateCanvasNodes"]
    args = {"canvas_id": str(canvas_id), "node_ids": [str(image.id)]}

    assert await generate.check(**args) is None
    choices = choices_of(generate, args)
    # the model it would run on first; 2.1 cannot take its reference; no clips, no clip model
    assert choices == {"image_model": ("nano-banana-pro", "nano-banana")}

    await generate.handler(**args, image_model="nano-banana")
    node = next(each for each in store.graphs[canvas_id].nodes if each.id == image.id)
    assert node.data["model"] == "nano-banana" and node.status == NodeStatus.QUEUED


async def test_nodes_on_different_models_may_each_keep_their_own(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[{"title": "Uno", "images": [{"prompt": "a", "model": "nano-banana"}, {"prompt": "b"}]}],
    )
    images = [node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN]
    generate = tools["GenerateCanvasNodes"]
    args = {"canvas_id": str(canvas_id), "node_ids": [str(node.id) for node in images]}

    assert await generate.check(**args) is None
    assert choices_of(generate, args)["image_model"][0] == canvas_tools.AS_EACH_NODE

    await generate.handler(**args, image_model=canvas_tools.AS_EACH_NODE)
    models_after = sorted(str(node.data.get("model")) for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)
    assert models_after == sorted(str(node.data.get("model")) for node in images)


async def test_a_model_that_cannot_run_the_batch_is_refused_before_asking(world):
    context, store, files, _ = world
    canvas_id = await open_board(context, store)
    files.add("refs/dron-01.jpg")
    store.files[files.project_.id] = {file.id for file in files.by_path.values()}
    tools = tools_of(context)
    await tools["BuildScenes"].handler(
        canvas_id=str(canvas_id),
        scenes=[{"title": "Llegada", "references": ["refs/dron-01.jpg"], "images": [{"prompt": "Aerial"}]}],
    )
    image = next(node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)

    refused = await tools["GenerateCanvasNodes"].check(
        canvas_id=str(canvas_id), node_ids=[str(image.id)], image_model="nano-banana-2.1"
    )
    assert refused is not None and "reference" in refused


async def test_a_pick_answered_in_another_worker_is_still_taken(world):
    context, store, _, _ = world
    canvas_id = await open_board(context, store)
    await tools_of(context)["BuildScenes"].handler(
        canvas_id=str(canvas_id), scenes=[{"title": "Uno", "images": [{"prompt": "a"}]}]
    )
    image = next(node for node in store.graphs[canvas_id].nodes if node.kind == NodeKind.IMAGE_GEN)
    # a fresh set of tools: its check never ran
    generate = tools_of(context)["GenerateCanvasNodes"]
    args = {"canvas_id": str(canvas_id), "node_ids": [str(image.id)]}

    assert "nano-banana" in choices_of(generate, args)["image_model"]
