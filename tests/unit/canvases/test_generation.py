import io
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image

from src.canvases import generation, models, ops, use_cases
from src.canvases.domain import Canvas, Graph, NodeStatus, Output, OutputKind
from src.core.exceptions import ValidationError
from tests.unit.canvases.memory import (
    NOW,
    MemoryCanvasStore,
    make_user,
    project_lookup,
    project_of,
)


def png(width: int = 1600, height: int = 900) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (40, 90, 160)).save(out, "PNG")
    return out.getvalue()


class FakeFal:
    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result
        self.calls: list[tuple[str, dict]] = []
        self.uploaded: list[str] = []
        self.waited: list[str] = []

    async def upload(self, name: str, data: bytes, content_type: str) -> str:
        self.uploaded.append(name)
        return f"https://cdn.example/{name}"

    async def submit(self, endpoint, body, timeout_seconds):
        self.calls.append((endpoint, body))
        return {"request_id": f"req-{len(self.calls)}", "endpoint": endpoint}

    async def wait(self, job, should_stop=None):
        self.waited.append(job["request_id"])
        return self.result

    async def download(self, url: str) -> bytes:
        return png() if url.endswith(".png") else b"mp4-bytes"


class FakeFiles:
    def __init__(self) -> None:
        self.stored: dict[UUID, tuple[bytes, str]] = {}
        self.paths: dict[str, UUID] = {}

    def add(self, data: bytes, content_type: str = "image/jpeg") -> UUID:
        file_id = uuid4()
        self.stored[file_id] = (data, content_type)
        return file_id

    async def read(self, file_id: UUID) -> tuple[bytes, str] | None:
        return self.stored.get(file_id)

    async def write(self, path: str, data: bytes, content_type: str) -> UUID:
        file_id = self.add(data, content_type)
        self.paths[path] = file_id
        return file_id


async def never_stop() -> bool:
    return False


@pytest.fixture
def store() -> MemoryCanvasStore:
    return MemoryCanvasStore()


@pytest.fixture
def user():
    return make_user()


async def board(store, user, batch: list[dict], style: str = "") -> Canvas:
    project = project_of(user)
    canvas = await use_cases.create_canvas(store, user, project.id, "GRE Video 07", project_lookup(project), style)
    store.files[canvas.project_id] = {
        UUID(op["data"]["fileId"]) for op in batch if op.get("kind") == "asset"
    }
    await use_cases.apply_ops(store, user, canvas.id, ops.parse(batch))
    return store.canvases[canvas.id]


async def test_queueing_marks_the_nodes_and_estimates_the_batch(store, user):
    first, second = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(first), "kind": "image_gen", "data": {"prompt": "Vista aérea", "count": 2}},
        {"op": "add_node", "id": str(second), "kind": "video_gen",
         "data": {"prompt": "Dron avanza", "duration": 5, "sound": False}},
    ])

    after, change, estimate = await generation.queue(store, user, canvas.id, [first, second])

    assert {node.status for node in change.nodes_upserted} == {NodeStatus.QUEUED}
    assert after.revision == canvas.revision + 1
    # two Nano Banana Pro images, and 5 s of Kling 3 without sound
    assert estimate.total_usd == Decimal("0.15") * 2 + Decimal("0.112") * 5
    assert (estimate.nodes, estimate.unpriced) == (2, 0)


async def test_a_batch_with_one_node_that_cannot_run_queues_none(store, user):
    ready, empty = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(ready), "kind": "image_gen", "data": {"prompt": "Vista aérea"}},
        {"op": "add_node", "id": str(empty), "kind": "image_gen"},
    ])

    with pytest.raises(ValidationError, match="has no prompt"):
        await generation.queue(store, user, canvas.id, [ready, empty])
    assert {node.status for node in store.graphs[canvas.id].nodes} == {NodeStatus.IDLE}


async def test_a_node_whose_input_has_no_take_yet_cannot_run(store, user):
    image, video = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "Terraza"}},
        {"op": "add_node", "id": str(video), "kind": "video_gen", "data": {"prompt": "Avanza"}},
        {"op": "add_edge", "sourceId": str(image), "targetId": str(video), "role": "start_frame"},
    ])

    with pytest.raises(ValidationError, match="generate it first"):
        await generation.queue(store, user, canvas.id, [video])


async def test_a_model_without_an_edit_endpoint_refuses_references(store, user):
    photo, image = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(photo), "kind": "asset", "data": {"fileId": str(uuid4())}},
        {"op": "add_node", "id": str(image), "kind": "image_gen",
         "data": {"prompt": "Vista", "model": models.NANO_BANANA_21}},
        {"op": "add_edge", "sourceId": str(photo), "targetId": str(image)},
    ])

    with pytest.raises(ValidationError, match="cannot use reference images"):
        await generation.queue(store, user, canvas.id, [image])


async def test_stopping_sets_busy_nodes_back_to_idle(store, user):
    image = uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "Vista"}},
    ])
    await generation.queue(store, user, canvas.id, [image])

    _, change = await generation.stop(store, user, canvas.id, [image])

    assert [node.status for node in change.nodes_upserted] == [NodeStatus.IDLE]


async def test_an_image_with_references_goes_to_the_edit_endpoint_with_the_style(store, user):
    files = FakeFiles()
    photo_file = files.add(b"jpeg")
    photo, image = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(photo), "kind": "asset", "data": {"fileId": str(photo_file)}},
        {"op": "add_node", "id": str(image), "kind": "image_gen",
         "data": {"prompt": "Quinta real, llegada", "resolution": "2K", "count": 2}},
        {"op": "add_edge", "sourceId": str(photo), "targetId": str(image)},
    ], style="Rubik, azul eléctrico")
    graph = store.graphs[canvas.id]
    node = next(each for each in graph.nodes if each.id == image)
    fal = FakeFal({"images": [{"url": "https://fal/a.png", "content_type": "image/png"},
                              {"url": "https://fal/b.png", "content_type": "image/png"}]})

    made = await generation.make(fal, files, canvas, node, generation.inputs_of(graph, node), never_stop)

    endpoint, body = fal.calls[0]
    assert endpoint == "fal-ai/nano-banana-pro/edit"
    assert body["image_urls"] == [f"https://cdn.example/{photo_file}.jpg"]
    assert body["resolution"] == "2K" and body["num_images"] == 2 and body["aspect_ratio"] == "16:9"
    assert body["prompt"].startswith("Quinta real, llegada") and "Rubik, azul eléctrico" in body["prompt"]
    assert [item.cost_usd for item in made] == [Decimal("0.15"), Decimal("0.15")]


async def test_a_clip_from_a_start_frame_always_says_whether_it_has_sound(store, user):
    files = FakeFiles()
    frame_file = files.add(png(), "image/png")
    image, video = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "Terraza"}},
        {"op": "add_node", "id": str(video), "kind": "video_gen", "data": {"prompt": "Avanza", "duration": 6}},
        {"op": "add_edge", "sourceId": str(image), "targetId": str(video), "role": "start_frame"},
    ])
    take = Output(id=uuid4(), node_id=image, file_id=frame_file, thumb_file_id=None, kind=OutputKind.IMAGE,
                  model="m", prompt="p", params={}, cost_usd=None, created_at=NOW)
    await store.add_output(take)
    await store.update_node(image, {"selected_output_id": take.id})
    graph = store.graphs[canvas.id]
    node = next(each for each in graph.nodes if each.id == video)
    fal = FakeFal({"video": {"url": "https://fal/clip.mp4"}})

    made = await generation.make(fal, files, canvas, node, generation.inputs_of(graph, node), never_stop)

    endpoint, body = fal.calls[0]
    assert endpoint == "fal-ai/kling-video/v3/pro/image-to-video"
    assert body["start_image_url"] == f"https://cdn.example/{frame_file}.png"
    # Kling 3 makes sound unless told not to, and bills more for it
    assert body["generate_audio"] is False
    assert body["duration"] == "6"
    assert made[0].cost_usd == Decimal("0.112") * 6


async def test_takes_are_saved_by_scene_numbered_after_the_earlier_ones_with_thumbnails(store, user):
    files = FakeFiles()
    section, image = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(section), "kind": "section",
         "data": {"title": "Quinta real · llegada", "sceneNumber": 1}},
        {"op": "add_node", "id": str(image), "kind": "image_gen", "sectionId": str(section),
         "data": {"prompt": "Vista"}},
    ])
    graph = store.graphs[canvas.id]
    node = next(each for each in graph.nodes if each.id == image)
    graph.outputs.append(Output(id=uuid4(), node_id=image, file_id=uuid4(), thumb_file_id=None, kind=OutputKind.IMAGE,
                                model="m", prompt="p", params={}, cost_usd=None, created_at=NOW))

    outputs = await generation.save(
        files, canvas, graph, node, [generation.Made(png(), "image/png", Decimal("0.15"))], now=NOW
    )

    stem = f"canvases/gre-video-07/S01_quinta-real-llegada_img_{str(image)[:6]}"
    assert f"{stem}_v2.png" in files.paths
    thumb_path = f"canvases/gre-video-07/.thumbs/S01_quinta-real-llegada_img_{str(image)[:6]}_v2.webp"
    assert outputs[0].thumb_file_id == files.paths[thumb_path]
    with Image.open(io.BytesIO(files.stored[outputs[0].thumb_file_id][0])) as thumb:
        assert max(thumb.size) == generation.THUMB_PIXELS
    assert outputs[0].model == models.DEFAULT_IMAGE_MODEL


def test_an_unpriced_model_is_counted_apart():
    graph = Graph()
    node = ops.plan(graph, uuid4(), ops.parse([
        {"op": "add_node", "kind": "image_gen", "data": {"prompt": "x", "model": models.NANO_BANANA_21}}
    ])).nodes_upserted[0]

    assert generation.check(Graph(nodes=[node]), node) is None


async def test_a_new_job_is_handed_over_to_be_kept_and_its_takes_name_it(store, user):
    files = FakeFiles()
    image = uuid4()
    canvas = await board(store, user, [{"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "x"}}])
    graph = store.graphs[canvas.id]
    node = graph.nodes[0]
    fal = FakeFal({"images": [{"url": "https://fal/a.png", "content_type": "image/png"}]})
    kept: list[dict] = []

    async def keep(job):
        kept.append(job)

    made = await generation.make(fal, files, canvas, node, generation.Inputs(), never_stop, on_submitted=keep)
    outputs = await generation.save(files, canvas, graph, node, made, now=NOW)

    assert [job["request_id"] for job in kept] == ["req-1"]
    assert outputs[0].params[generation.REQUEST_PARAM] == "req-1"
    graph.outputs.extend(outputs)
    assert generation.already_saved(graph, node, "req-1")
    assert not generation.already_saved(graph, node, "req-2")


async def test_a_node_taken_over_collects_its_job_without_sending_anything_again(store, user):
    files = FakeFiles()
    photo_file = files.add(b"jpeg")
    photo, image = uuid4(), uuid4()
    canvas = await board(store, user, [
        {"op": "add_node", "id": str(photo), "kind": "asset", "data": {"fileId": str(photo_file)}},
        {"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "x"}},
        {"op": "add_edge", "sourceId": str(photo), "targetId": str(image)},
    ])
    node = next(each for each in store.graphs[canvas.id].nodes if each.id == image)
    fal = FakeFal({"images": [{"url": "https://fal/a.png", "content_type": "image/png"}]})

    made = await generation.make(
        fal, files, canvas, node, generation.Inputs(), never_stop, job={"request_id": "left-behind"}
    )

    assert fal.calls == [] and fal.uploaded == []
    assert fal.waited == ["left-behind"]
    assert made[0].request_id == "left-behind"


async def test_queueing_and_stopping_drop_any_old_job(store, user):
    image = uuid4()
    canvas = await board(store, user, [{"op": "add_node", "id": str(image), "kind": "image_gen", "data": {"prompt": "x"}}])
    await store.update_node(image, {"job": {"request_id": "old"}})

    await generation.queue(store, user, canvas.id, [image])
    assert store.graphs[canvas.id].nodes[0].job is None

    await store.update_node(image, {"job": {"request_id": "running"}})
    await generation.stop(store, user, canvas.id, [image])
    assert store.graphs[canvas.id].nodes[0].job is None
