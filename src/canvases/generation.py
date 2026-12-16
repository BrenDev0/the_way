"""Generating a node's image or clip.

Queueing (`queue`) is quick and runs in the request: it checks every node can run, marks
them queued, and says what the batch is estimated to cost. Each node then runs as a job of
its own on the worker (`tasks.run_canvas_node` -> `execute`): it uploads the node's inputs
to fal, waits for the result, saves each image or clip as a project file with a thumbnail,
and adds it to the node as a new take. Every step is published, so the board fills in as
results arrive. Stopping a node sets it back to idle; the job sees that and cancels.

A node's inputs are the takes selected on the nodes connected to it: a reference photo's
file, an image node's chosen image. A node whose input has no take yet cannot run.
"""

import asyncio
import io
import logging
import re
import tempfile
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID, uuid4

from PIL import Image

from src.core.exceptions import ValidationError
from src.core.fal.client import FalError, FalStopped
from src.video import config as video_config

from . import models
from .domain import (
    Canvas,
    Change,
    EdgeRole,
    Graph,
    Node,
    NodeKind,
    NodeStatus,
    Output,
    OutputKind,
)
from .ports import CanvasStore, Owner
from .use_cases import get_canvas

logger = logging.getLogger(__name__)

THUMB_PIXELS = 384
MAX_INPUT_BYTES = 30 * 1024 * 1024


@dataclass
class Inputs:
    references: list[UUID] = field(default_factory=list)
    start_frame: UUID | None = None
    end_frame: UUID | None = None


@dataclass
class Estimate:
    nodes: int = 0
    total_usd: Decimal = Decimal(0)
    # nodes whose model has no known list price: the total leaves them out
    unpriced: int = 0


def inputs_of(graph: Graph, node: Node) -> Inputs:
    """The files a node generates from. Raises ValidationError naming a connected node
    that has nothing to pass on yet."""
    nodes = {each.id: each for each in graph.nodes}
    outputs = {output.id: output for output in graph.outputs}
    found = Inputs()
    for edge in graph.edges:
        if edge.target_id != node.id:
            continue
        source = nodes[edge.source_id]
        if source.kind == NodeKind.ASSET:
            file_id = UUID(str(source.data["fileId"]))
        else:
            take = outputs.get(source.selected_output_id) if source.selected_output_id else None
            if take is None:
                raise ValidationError(
                    message=f"{_name(source)} has nothing to pass on yet: generate it first",
                    code="canvas_input_not_ready",
                )
            file_id = take.file_id
        if edge.role == EdgeRole.START_FRAME:
            found.start_frame = file_id
        elif edge.role == EdgeRole.END_FRAME:
            found.end_frame = file_id
        else:
            found.references.append(file_id)
    return found


def check(graph: Graph, node: Node) -> Decimal | None:
    """Raises ValidationError when the node cannot run as it is; returns its estimated cost."""
    if node.kind not in (NodeKind.IMAGE_GEN, NodeKind.VIDEO_GEN):
        raise ValidationError(message=f"{_name(node)} is not an image or video node", code="canvas_not_generator")
    if node.status in (NodeStatus.QUEUED, NodeStatus.RUNNING):
        raise ValidationError(message=f"{_name(node)} is already generating", code="canvas_node_busy")
    if not str(node.data.get("prompt", "")).strip():
        raise ValidationError(message=f"{_name(node)} has no prompt", code="canvas_prompt_missing")
    inputs = inputs_of(graph, node)
    try:
        if node.kind == NodeKind.IMAGE_GEN:
            _, image = models.image_model(str(node.data.get("model", "")))
            if inputs.references and image.edit is None:
                raise ValidationError(
                    message=f"{image.label} cannot use reference images ({_name(node)}): pick another model",
                    code="canvas_model_no_references",
                )
            return models.image_cost(image, str(node.data["resolution"]), int(node.data["count"]))
        key, video = models.video_model(str(node.data.get("model", "")))
        family = video_config.MODELS_BY_KEY[key]
        if inputs.start_frame is not None and family.image is None:
            raise ValidationError(
                message=f"{video.label} cannot start from an image ({_name(node)}): pick another model",
                code="canvas_model_no_frames",
            )
        if inputs.start_frame is None and family.text is None:
            raise ValidationError(
                message=f"{video.label} needs a start frame ({_name(node)}): connect an image to it",
                code="canvas_start_frame_missing",
            )
        return models.video_cost(video, int(node.data["duration"]), bool(node.data["sound"]))
    except KeyError as exc:
        raise ValidationError(message=f"{_name(node)}: {exc.args[0]}", code="canvas_model_unknown") from exc


async def queue(
    store: CanvasStore, user: Owner, canvas_id: UUID, node_ids: list[UUID]
) -> tuple[Canvas, Change, Estimate]:
    """Marks the nodes queued, all or none. The caller commits, publishes, then sends each
    node to the worker."""
    await get_canvas(store, user, canvas_id)
    canvas = await store.lock_canvas(canvas_id)
    graph = await store.load_graph(canvas_id)
    nodes = {node.id: node for node in graph.nodes}
    estimate = Estimate()
    queued: list[Node] = []
    for node_id in dict.fromkeys(node_ids):
        node = nodes.get(node_id)
        if node is None:
            raise ValidationError(message=f"There is no node {node_id} on this canvas", code="canvas_node_not_found")
        cost = check(graph, node)
        estimate.nodes += 1
        if cost is None:
            estimate.unpriced += 1
        else:
            estimate.total_usd += cost
        queued.append(node)
    if not queued:
        return canvas, Change(), estimate
    changed = []
    for node in queued:
        updated = await store.update_node(node.id, {"status": NodeStatus.QUEUED, "error": None, "job": None})
        assert updated is not None
        changed.append(updated)
    canvas = await store.update_canvas(canvas_id, {"revision": canvas.revision + 1})
    return canvas, Change(nodes_upserted=changed), estimate


async def stop(store: CanvasStore, user: Owner, canvas_id: UUID, node_ids: list[UUID]) -> tuple[Canvas, Change]:
    """Sets queued or running nodes back to idle; their jobs see it and cancel."""
    await get_canvas(store, user, canvas_id)
    canvas = await store.lock_canvas(canvas_id)
    graph = await store.load_graph(canvas_id)
    wanted = set(node_ids)
    changed = []
    for node in graph.nodes:
        if node.id in wanted and node.status in (NodeStatus.QUEUED, NodeStatus.RUNNING):
            updated = await store.update_node(node.id, {"status": NodeStatus.IDLE, "error": None, "job": None})
            assert updated is not None
            changed.append(updated)
    if not changed:
        return canvas, Change()
    canvas = await store.update_canvas(canvas_id, {"revision": canvas.revision + 1})
    return canvas, Change(nodes_upserted=changed)


# --- running one node, on the worker --------------------------------------------------


class Fal(Protocol):
    async def upload(self, name: str, data: bytes, content_type: str) -> str: ...

    async def submit(self, endpoint: str, body: dict[str, Any], timeout_seconds: float) -> dict[str, Any]: ...

    async def wait(
        self, job: dict[str, Any], should_stop: Callable[[], Awaitable[bool]] | None = None
    ) -> dict[str, Any]: ...

    async def download(self, url: str) -> bytes: ...


class Files(Protocol):
    """What a run needs of the user's project files."""

    async def read(self, file_id: UUID) -> tuple[bytes, str] | None: ...

    async def write(self, path: str, data: bytes, content_type: str) -> UUID: ...


@dataclass
class Made:
    data: bytes
    content_type: str
    cost_usd: Decimal | None
    # the fal job it came from, kept on the take so the job is never saved twice
    request_id: str | None = None


# the take's param naming its fal job
REQUEST_PARAM = "falRequestId"


def prompt_for(canvas: Canvas, node: Node) -> str:
    prompt = str(node.data.get("prompt", "")).strip()
    style = canvas.style_prompt.strip()
    return f"{prompt}\n\nVisual direction for the whole video: {style}" if style else prompt


async def make(
    fal: Fal,
    files: Files,
    canvas: Canvas,
    node: Node,
    inputs: Inputs,
    should_stop: Callable[[], Awaitable[bool]],
    job: dict[str, Any] | None = None,
    on_submitted: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> list[Made]:
    """Calls the node's model and returns what it made. Raises FalError, FalStopped or
    ValidationError.

    With `job` -- a node taken over from a worker that stopped -- nothing is sent again:
    that job's result is collected. Otherwise the new job goes to `on_submitted` as soon as
    fal has it, to be kept on the node for just that."""
    if job is None:
        endpoint, body, timeout = await _request(fal, files, canvas, node, inputs)
        job = await fal.submit(endpoint, body, timeout)
        if on_submitted is not None:
            await on_submitted(job)
    result = await fal.wait(job, should_stop)
    made = await _collect(fal, node, result)
    for item in made:
        item.request_id = str(job["request_id"])
    return made


async def _request(fal: Fal, files: Files, canvas: Canvas, node: Node, inputs: Inputs) -> tuple[str, dict, float]:
    """The endpoint, body and time limit for the node's job, its inputs on fal's CDN."""

    async def upload(file_id: UUID) -> str:
        found = await files.read(file_id)
        if found is None:
            raise ValidationError(message="An input file is gone from the project", code="canvas_input_missing")
        data, content_type = found
        if len(data) > MAX_INPUT_BYTES:
            raise ValidationError(message="An input file is over 30 MB", code="canvas_input_too_large")
        return await fal.upload(f"{file_id}.{_extension(content_type)}", data, content_type)

    prompt = prompt_for(canvas, node)
    if node.kind == NodeKind.IMAGE_GEN:
        _, image = models.image_model(str(node.data.get("model", "")))
        body: dict[str, Any] = {
            "prompt": prompt,
            "num_images": int(node.data["count"]),
            "aspect_ratio": node.data["aspect"],
            "output_format": "png",
        }
        if image.takes_resolution:
            body["resolution"] = node.data["resolution"]
        endpoint = image.text
        if inputs.references:
            assert image.edit is not None
            endpoint = image.edit
            body["image_urls"] = [await upload(file_id) for file_id in inputs.references]
        return endpoint, body, models.IMAGE_TIMEOUT_SECONDS

    key, video = models.video_model(str(node.data.get("model", "")))
    family = video_config.MODELS_BY_KEY[key]
    seconds = _seconds(node)
    body = {"prompt": prompt, "duration": seconds if family.seconds_as_int else str(seconds)}
    if video.sound_field:
        body[video.sound_field] = bool(node.data["sound"])
    if inputs.start_frame is not None:
        if family.image is None:
            raise ValidationError(message=f"{video.label} cannot start from an image", code="canvas_model_no_frames")
        endpoint = family.image
        body[family.image_field] = await upload(inputs.start_frame)
        if inputs.end_frame is not None:
            body["end_image_url"] = await upload(inputs.end_frame)
    else:
        if family.text is None:
            raise ValidationError(message=f"{video.label} needs a start frame", code="canvas_start_frame_missing")
        endpoint = family.text
        if node.data["aspect"] in family.aspect_ratios:
            body["aspect_ratio"] = node.data["aspect"]
    return endpoint, body, models.VIDEO_TIMEOUT_SECONDS


async def _collect(fal: Fal, node: Node, result: dict[str, Any]) -> list[Made]:
    """What a finished job made, downloaded."""
    if node.kind == NodeKind.IMAGE_GEN:
        _, image = models.image_model(str(node.data.get("model", "")))
        pictures = [picture for picture in result.get("images") or [] if picture.get("url")]
        if not pictures:
            raise FalError(f"no image came back: {str(result)[:300]}")
        reported = (result.get("usage") or {}).get("cost")
        listed = models.image_cost(image, str(node.data["resolution"]), 1)
        each = Decimal(str(reported)) / len(pictures) if reported is not None else listed
        return [
            Made(await fal.download(picture["url"]), str(picture.get("content_type") or "image/png"), each)
            for picture in pictures
        ]
    _, video = models.video_model(str(node.data.get("model", "")))
    url = (result.get("video") or {}).get("url")
    if not url:
        raise FalError(f"no video came back: {str(result)[:300]}")
    return [Made(await fal.download(url), "video/mp4", models.video_cost(video, _seconds(node), bool(node.data["sound"])))]


def _seconds(node: Node) -> int:
    key, _ = models.video_model(str(node.data.get("model", "")))
    family = video_config.MODELS_BY_KEY[key]
    return min(max(int(node.data["duration"]), family.min_seconds), family.max_seconds)


def already_saved(graph: Graph, node: Node, request_id: str) -> bool:
    """Whether this job's takes are on the node already: a job collected twice adds nothing."""
    return any(
        output.node_id == node.id and output.params.get(REQUEST_PARAM) == request_id for output in graph.outputs
    )


def thumbnail_of_image(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as picture:
        picture.thumbnail((THUMB_PIXELS, THUMB_PIXELS))
        out = io.BytesIO()
        picture.convert("RGBA" if picture.mode in ("RGBA", "LA", "P") else "RGB").save(out, "WEBP", quality=80)
        return out.getvalue()


async def thumbnail_of_video(data: bytes) -> bytes | None:
    """A poster frame, half a second in; None when ffmpeg cannot make one."""
    with tempfile.TemporaryDirectory() as folder:
        source, poster = Path(folder) / "clip.mp4", Path(folder) / "poster.webp"
        source.write_bytes(data)
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-ss", "0.5", "-i", str(source), "-frames:v", "1",
            "-vf", f"scale={THUMB_PIXELS}:-2", str(poster),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, errors = await process.communicate()
        if process.returncode != 0 or not poster.exists():
            logger.warning("No poster frame: %s", errors.decode(errors="replace")[:300])
            return None
        return poster.read_bytes()


def file_stem(canvas: Canvas, graph: Graph, node: Node) -> str:
    """Where a node's takes are saved: canvases/<canvas>/S01_<scene>_<node>, readable in a
    file browser and in the editor's bin."""
    sections = {each.id: each for each in graph.nodes if each.kind == NodeKind.SECTION}
    section = sections.get(node.section_id) if node.section_id else None
    parts = []
    if section is not None:
        number = section.data.get("sceneNumber")
        parts.append(f"S{int(number):02d}" if isinstance(number, int) else "S")
        parts.append(slug(str(section.data.get("title", ""))))
    parts.append("img" if node.kind == NodeKind.IMAGE_GEN else "vid")
    parts.append(str(node.id)[:6])
    return f"canvases/{slug(canvas.title) or 'canvas'}/" + "_".join(part for part in parts if part)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "-", plain).strip("-").lower()[:40]


async def save(
    files: Files, canvas: Canvas, graph: Graph, node: Node, made: list[Made], now: datetime | None = None
) -> list[Output]:
    """Saves what a run made as new takes, numbered after the node's earlier ones."""
    stem = file_stem(canvas, graph, node)
    earlier = sum(1 for output in graph.outputs if output.node_id == node.id)
    kind = OutputKind.IMAGE if node.kind == NodeKind.IMAGE_GEN else OutputKind.VIDEO
    taken = []
    for number, item in enumerate(made, earlier + 1):
        path = f"{stem}_v{number}.{_extension(item.content_type)}"
        file_id = await files.write(path, item.data, item.content_type)
        poster = thumbnail_of_image(item.data) if kind == OutputKind.IMAGE else await thumbnail_of_video(item.data)
        thumb_id = await files.write(f"{_folder(stem)}/.thumbs/{_base(path)}.webp", poster, "image/webp") if poster else None
        taken.append(
            Output(
                id=uuid4(),
                node_id=node.id,
                file_id=file_id,
                thumb_file_id=thumb_id,
                kind=kind,
                model=str(node.data.get("model") or _default_model(node)),
                prompt=prompt_for(canvas, node),
                params={
                    **{key: value for key, value in node.data.items() if key not in ("prompt", "model")},
                    **({REQUEST_PARAM: item.request_id} if item.request_id else {}),
                },
                cost_usd=item.cost_usd,
                created_at=now or datetime.now(UTC),
            )
        )
    return taken


def failure(exc: Exception) -> str:
    """What a failed node shows."""
    if isinstance(exc, FalStopped):
        return f"Abandoned: {exc}"
    if isinstance(exc, FalError | ValidationError):
        return str(exc)
    return "Something went wrong generating this node"


def _default_model(node: Node) -> str:
    return models.DEFAULT_IMAGE_MODEL if node.kind == NodeKind.IMAGE_GEN else models.DEFAULT_VIDEO_MODEL


def _name(node: Node) -> str:
    label = node.data.get("title") or node.data.get("prompt") or node.kind
    text = str(label).strip().replace("\n", " ")
    return f"'{text[:40]}'"


def _extension(content_type: str) -> str:
    return {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "video/mp4": "mp4"}.get(content_type, "bin")


def _folder(path: str) -> str:
    return path.rsplit("/", 1)[0]


def _base(path: str) -> str:
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
