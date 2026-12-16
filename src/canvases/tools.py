"""The agent's canvas tools: open a board, build it from a script, read it, change it,
and generate its images and clips.

Every change is committed and published as the call ends (CanvasAccess), so the user sees
the board change in its window while the agent works. Only generating spends money, and
only it asks the user first.
"""

import base64
import io
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID, uuid4

from PIL import Image, ImageDraw

from src.assistants.context import ToolContext
from src.core.exceptions import ApplicationError, NotFoundError
from src.core.tools.domain import Tool, ToolImage, ToolOutput
from src.projects.domain import Project

from . import generation, layout, models, use_cases
from . import ops as canvas_ops
from .domain import Canvas, Graph, Node, NodeKind, Output
from .ports import CanvasAccess
from .tool_schemas import (
    ArrangeCanvas,
    BuildScenes,
    EditCanvas,
    GenerateCanvasNodes,
    ListCanvases,
    OpenCanvas,
    ReadCanvas,
    SceneSpec,
    SelectCanvasTake,
    SetCanvasStyle,
)

logger = logging.getLogger(__name__)

NAMES = (
    ListCanvases.__name__,
    OpenCanvas.__name__,
    ReadCanvas.__name__,
    BuildScenes.__name__,
    EditCanvas.__name__,
    ArrangeCanvas.__name__,
    SetCanvasStyle.__name__,
    SelectCanvasTake.__name__,
    GenerateCanvasNodes.__name__,
)

SHEET_COLUMNS = 4
SHEET_TILES = 16
TILE = 320
LABEL_HEIGHT = 28
MAX_SHEETS = 2


@dataclass(frozen=True)
class _Owner:
    id: UUID
    organization_id: UUID


def available(context: ToolContext) -> bool:
    return context.ports.canvases is not None


def build(context: ToolContext) -> dict[str, Tool]:
    access: CanvasAccess | None = context.ports.canvases
    if access is None:
        return {}
    owner = _Owner(id=context.user_id, organization_id=context.organization_id)
    files = context.files
    # each GenerateCanvasNodes call's batch as its check found it: its size, and the models
    # the user may pick for it (costs are recorded on the takes, never shown to the user)
    batches: dict[tuple[str, tuple[str, ...]], Batch] = {}

    async def project_of(canvas: Canvas) -> Project:
        for project in await files.projects():
            if project.id == canvas.project_id:
                return project
        raise ApplicationError(message="The canvas's project is gone", code="canvas_project_missing", status_code=404)

    async def list_canvases() -> str:
        async with access.session() as store:
            canvases = await use_cases.list_canvases(store, owner)
        if not canvases:
            return "The user has no canvases yet. OpenCanvas makes one."
        return "\n".join(f"- {canvas.title} (id {canvas.id}), revision {canvas.revision}" for canvas in canvases)

    async def open_canvas(project: str, title: str, style: str = "") -> str:
        target = await files.project(project)
        async with access.session() as store:
            existing = next(
                (
                    canvas
                    for canvas in await use_cases.list_canvases(store, owner)
                    if canvas.title.lower() == title.strip().lower() and canvas.project_id == target.id
                ),
                None,
            )
            if existing is not None:
                canvas, graph = existing, await store.load_graph(existing.id)
            else:

                async def get_project_fn(project_id: UUID, organization_id: UUID) -> Project | None:
                    return target if (project_id, organization_id) == (target.id, target.organization_id) else None

                canvas = await use_cases.create_canvas(store, owner, target.id, title, get_project_fn, style)
                graph = Graph()
        # the first line is read by the desktop app, which opens the canvas's window
        state = "opened" if existing else "made"
        return (
            f"CANVAS_ID: {canvas.id}\n"
            f"Canvas '{canvas.title}' {state} in {target.name} and shown on the user's screen. "
            f"It has {len(graph.nodes)} nodes. Build it with BuildScenes."
        )

    async def read_canvas(canvas_id: str, look: bool = False, node_ids: list[str] | None = None) -> str | ToolOutput:
        async with access.session() as store:
            canvas, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
        text = describe(canvas, graph)
        if not look:
            return text
        wanted = {UUID(node_id) for node_id in node_ids or []}
        sheets, note = await contact_sheets(graph, wanted)
        if not sheets:
            return text + "\n\n(No node has a take to show yet.)"
        return ToolOutput(text=text + (f"\n\n{note}" if note else ""), images=tuple(sheets))

    async def contact_sheets(graph: Graph, wanted: set[UUID]) -> tuple[list[ToolImage], str]:
        """Every take of each node (or of `wanted`), labelled 'S01 img1 v2', the selected
        one checked. When they do not all fit, only the selected ones -- and a note saying so."""
        labels = labels_of(graph)
        nodes = [
            node for node in sorted(graph.nodes, key=lambda node: (node.y, node.x))
            if (not wanted or node.id in wanted) and node.kind in (NodeKind.IMAGE_GEN, NodeKind.VIDEO_GEN)
        ]
        every = [(node, number, take) for node in nodes for number, take in enumerate(takes_of(graph, node), 1)]
        room = SHEET_TILES * MAX_SHEETS
        note = ""
        if len(every) > room:
            every = [(node, number, take) for node, number, take in every if take.id == shown_take(graph, node)]
            note = (
                "(Only the selected takes are shown: there are too many to show them all. "
                "Read again with node_ids to see every take of some nodes.)"
            )
        tiles: list[tuple[str, bytes]] = []
        for node, number, take in every[:room]:
            found = await files.bytes_of(take.thumb_file_id or take.file_id)
            if found is not None:
                mark = " \u2713" if take.id == shown_take(graph, node) else ""
                tiles.append((f"{labels[node.id]} v{number}{mark}", found[0]))
        sheets = [sheet(tiles[start : start + SHEET_TILES]) for start in range(0, len(tiles), SHEET_TILES)]
        return sheets, note

    async def build_scenes(canvas_id: str, scenes: list[dict[str, Any]]) -> str:
        parsed = [SceneSpec.model_validate(each) for each in scenes]
        async with access.session() as store:
            canvas, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            project = await project_of(canvas)
            assets = {
                str(node.data.get("fileId")): node.id for node in graph.nodes if node.kind == NodeKind.ASSET
            }
            node_ids = {node.id for node in graph.nodes}
            new_assets: dict[UUID, dict[str, Any]] = {}

            async def asset(reference: str) -> UUID:
                try:
                    as_id = UUID(reference)
                except ValueError:
                    as_id = None
                if as_id is not None and as_id in node_ids:
                    return as_id
                found = await files.file(project, reference)
                if str(found.id) in assets:
                    return assets[str(found.id)]
                made = uuid4()
                media = "video" if found.content_type.startswith("video/") else "image"
                new_assets[made] = {"fileId": str(found.id), "name": found.name, "media": media}
                assets[str(found.id)] = made
                return made

            # A scene already on the board is left alone: the same call made twice (a turn
            # resumed after an interruption) adds nothing the second time.
            present = {_scene_key(node.data) for node in graph.nodes if node.kind == NodeKind.SECTION}
            skipped = [spec for spec in parsed if _scene_key(spec.model_dump()) in present]
            parsed = [spec for spec in parsed if _scene_key(spec.model_dump()) not in present]
            if not parsed:
                return (
                    f"Nothing added: all {len(skipped)} scenes are on the canvas already ({_scene_names(skipped)}). "
                    "Change them with EditCanvas."
                )

            plan = []
            for spec in parsed:
                scene_refs = [await asset(reference) for reference in spec.references]
                images = []
                for image in spec.images:
                    own = [await asset(reference) for reference in image.references]
                    images.append(
                        layout.SceneImage(
                            prompt=image.prompt,
                            references=own,
                            data={
                                "model": image.model,
                                "resolution": image.resolution,
                                "aspect": image.aspect,
                                "count": image.count,
                            },
                        )
                    )
                video = None
                if spec.video is not None:
                    video = layout.SceneVideo(
                        prompt=spec.video.prompt,
                        start_from=spec.video.start_from,
                        data={
                            "model": spec.video.model,
                            "duration": spec.video.duration,
                            "sound": spec.video.sound,
                            "aspect": spec.images[0].aspect if spec.images else "16:9",
                        },
                    )
                plan.append(
                    layout.Scene(
                        title=spec.title,
                        number=spec.number,
                        block=spec.block,
                        shot_type=spec.shot_type,
                        voice_over=spec.voice_over,
                        timecode=spec.timecode,
                        references=scene_refs,
                        images=images,
                        video=video,
                    )
                )
            last_block = next(
                (
                    str(node.data.get("block"))
                    for node in sorted(graph.nodes, key=lambda node: -node.y)
                    if node.kind == NodeKind.SECTION and node.data.get("block")
                ),
                None,
            )
            batch, _ = layout.scene_ops(plan, layout.bottom(graph), last_block, new_assets)
            canvas, change = await use_cases.apply_ops(store, owner, canvas.id, canvas_ops.parse(batch))
        await access.publish(canvas, change)
        image_count = sum(1 for node in change.nodes_upserted if node.kind == NodeKind.IMAGE_GEN)
        video_count = sum(1 for node in change.nodes_upserted if node.kind == NodeKind.VIDEO_GEN)
        already = (
            f" Skipped {len(skipped)} already on the canvas ({_scene_names(skipped)}): change those with EditCanvas."
            if skipped
            else ""
        )
        return (
            f"Added {len(parsed)} scenes: {image_count} image nodes, {video_count} clip nodes, {len(new_assets)} reference "
            f"images (revision {canvas.revision}).{already} Nothing has been generated. ReadCanvas gives the node ids "
            "for GenerateCanvasNodes."
        )

    async def edit_canvas(canvas_id: str, ops: list[dict[str, Any]]) -> str:
        batch = canvas_ops.parse(ops)
        async with access.session() as store:
            canvas, change = await use_cases.apply_ops(store, owner, UUID(canvas_id), batch)
        await access.publish(canvas, change)
        return (
            f"Done (revision {canvas.revision}): {len(change.nodes_upserted)} nodes added or changed, "
            f"{len(change.nodes_deleted)} deleted, {len(change.edges_upserted)} connections added, "
            f"{len(change.edges_deleted)} removed."
        )

    async def arrange_canvas(canvas_id: str) -> str:
        async with access.session() as store:
            canvas, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            batch = layout.arrange_ops(graph)
            if not batch:
                return "The canvas is empty."
            canvas, change = await use_cases.apply_ops(store, owner, canvas.id, canvas_ops.parse(batch))
        await access.publish(canvas, change)
        return f"Laid out again in scene rows (revision {canvas.revision})."

    async def select_canvas_take(canvas_id: str, node_id: str, take: int) -> str:
        async with access.session() as store:
            canvas, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            node = next((each for each in graph.nodes if each.id == UUID(node_id)), None)
            if node is None:
                raise NotFoundError(message=f"There is no node {node_id} on this canvas", code="canvas_node_not_found")
            takes = takes_of(graph, node)
            if not 1 <= take <= len(takes):
                raise NotFoundError(
                    message=f"{labels_of(graph)[node.id]} has {len(takes)} takes: choose v1 to v{len(takes)}",
                    code="canvas_output_not_found",
                )
            canvas, change = await use_cases.select_output(store, owner, canvas.id, node.id, takes[take - 1].id)
        await access.publish(canvas, change)
        return f"{labels_of(graph)[node.id]} now shows v{take}."

    async def set_canvas_style(canvas_id: str, style: str) -> str:
        async with access.session() as store:
            canvas, change = await use_cases.update_canvas(store, owner, UUID(canvas_id), style_prompt=style)
        await access.publish(canvas, change)
        return "Style set. Generations from now on use it; takes already made keep theirs."

    def _key(canvas_id: str, node_ids: Sequence[str]) -> tuple[str, tuple[str, ...]]:
        return canvas_id, tuple(node_ids)

    async def check_generate(
        canvas_id: str, node_ids: list[str], image_model: str | None = None, video_model: str | None = None
    ) -> str | None:
        """Refuses a batch that cannot run before the user is asked, and works out which
        models the user can pick for it: those every node of the kind can run on."""
        try:
            ids = list(dict.fromkeys(UUID(node_id) for node_id in node_ids))
            async with access.session() as store:
                _, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            nodes = {node.id: node for node in graph.nodes}
            missing = next((node_id for node_id in ids if node_id not in nodes), None)
            if missing is not None:
                return f"There is no node {missing} on this canvas."
            batch = [nodes[node_id] for node_id in ids]
            for node in batch:
                generation.check(graph, with_model(node, image_model, video_model))
        except (ValueError, ApplicationError) as exc:
            return str(exc)
        batches[_key(canvas_id, node_ids)] = Batch(
            nodes=len(batch),
            image=model_options(graph, batch, NodeKind.IMAGE_GEN, models.IMAGE_MODELS, image_model),
            video=model_options(graph, batch, NodeKind.VIDEO_GEN, models.VIDEO_MODELS, video_model),
        )
        return None

    def choices_generate(canvas_id: str, node_ids: list[str], **_: Any) -> dict[str, tuple[str, ...]]:
        batch = batches.get(_key(canvas_id, node_ids))
        if batch is None:
            # answered after a restart, or in another worker: any known model is taken, and
            # queueing checks every node against it before anything runs
            return {
                "image_model": (AS_EACH_NODE, *models.IMAGE_MODELS),
                "video_model": (AS_EACH_NODE, *models.VIDEO_MODELS),
            }
        return {
            name: options
            for name, options in (("image_model", batch.image), ("video_model", batch.video))
            if len(options) > 1
        }

    def preview_generate(canvas_id: str, node_ids: list[str], **_: Any) -> str:
        batch = batches.get(_key(canvas_id, node_ids))
        count = batch.nodes if batch is not None else len(node_ids)
        return f"Generate {count} node{'' if count == 1 else 's'}."

    def describe_generate(canvas_id: str, node_ids: list[str], **_: Any) -> str:
        return f"generate {len(node_ids)} canvas node{'' if len(node_ids) == 1 else 's'}"

    async def generate_canvas_nodes(
        canvas_id: str, node_ids: list[str], image_model: str | None = None, video_model: str | None = None
    ) -> str:
        image_model, video_model = picked(image_model), picked(video_model)
        chosen = [model for model in (image_model, video_model) if model]
        async with access.session() as store:
            _, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            wanted = {UUID(node_id) for node_id in node_ids}
            # the model picked at approval goes on the nodes: the board shows what made each take
            ops = [
                {"op": "update_node", "id": str(node.id), "data": {"model": model}}
                for node in graph.nodes
                if node.id in wanted
                and (model := image_model if node.kind == NodeKind.IMAGE_GEN else video_model if node.kind == NodeKind.VIDEO_GEN else None)
                and node.data.get("model") != model
            ]
            if ops:
                canvas, change = await use_cases.apply_ops(store, owner, UUID(canvas_id), canvas_ops.parse(ops))
                await access.publish(canvas, change)
            canvas, change, estimate = await generation.queue(
                store, owner, UUID(canvas_id), [UUID(node_id) for node_id in node_ids]
            )
        await access.publish(canvas, change)
        await access.enqueue(canvas.id, [node.id for node in change.nodes_upserted])
        batches.pop(_key(canvas_id, node_ids), None)
        using = f" with {', '.join(model_label(model) for model in chosen)}" if chosen else ""
        return (
            f"{estimate.nodes} nodes queued{using}. They run in the background and appear on the "
            "canvas as they finish; do not wait for them. Tell the user, and stop."
        )

    return {
        ListCanvases.__name__: Tool(schema=ListCanvases, handler=list_canvases),
        OpenCanvas.__name__: Tool(schema=OpenCanvas, handler=open_canvas),
        ReadCanvas.__name__: Tool(schema=ReadCanvas, handler=read_canvas),
        BuildScenes.__name__: Tool(schema=BuildScenes, handler=build_scenes),
        EditCanvas.__name__: Tool(schema=EditCanvas, handler=edit_canvas),
        ArrangeCanvas.__name__: Tool(schema=ArrangeCanvas, handler=arrange_canvas),
        SetCanvasStyle.__name__: Tool(schema=SetCanvasStyle, handler=set_canvas_style),
        SelectCanvasTake.__name__: Tool(schema=SelectCanvasTake, handler=select_canvas_take),
        GenerateCanvasNodes.__name__: Tool(
            schema=GenerateCanvasNodes,
            handler=generate_canvas_nodes,
            requires_approval=True,
            always_ask=True,
            check=check_generate,
            choices=choices_generate,
            preview=preview_generate,
            describe=describe_generate,
        ),
    }


# --- what the agent reads ------------------------------------------------------------


def _scene_key(data: dict[str, Any]) -> tuple[str, str]:
    """What makes two scenes the same: the script's number, else the title."""
    number = data.get("sceneNumber", data.get("number"))
    if isinstance(number, int):
        return ("number", str(number))
    return ("title", " ".join(str(data.get("title") or "").lower().split()))


def _scene_names(specs: list[SceneSpec]) -> str:
    names = [f"S{spec.number:02d}" if spec.number is not None else f"'{spec.title}'" for spec in specs]
    return ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")


@dataclass(frozen=True)
class Batch:
    nodes: int
    image: tuple[str, ...]
    video: tuple[str, ...]


# offered when the nodes of a batch are on different models: each keeps its own
AS_EACH_NODE = "as-each-node"


def with_model(node: Node, image_model: str | None, video_model: str | None) -> Node:
    """The node as it would run with the model picked for its kind."""
    image_model, video_model = picked(image_model), picked(video_model)
    model = image_model if node.kind == NodeKind.IMAGE_GEN else video_model if node.kind == NodeKind.VIDEO_GEN else None
    return replace(node, data={**node.data, "model": model}) if model else node


def model_options(
    graph: Graph, batch: list[Node], kind: NodeKind, known: Mapping[str, Any], asked: str | None
) -> tuple[str, ...]:
    """The models every node of `kind` in the batch can run on, the one it would run on first:
    the one asked for, else the one they share -- or, when they differ, each keeping its own."""
    of_kind = [node for node in batch if node.kind == kind]
    if not of_kind:
        return ()
    default = models.DEFAULT_IMAGE_MODEL if kind == NodeKind.IMAGE_GEN else models.DEFAULT_VIDEO_MODEL

    def runs_on(model: str) -> bool:
        try:
            for node in of_kind:
                generation.check(graph, replace(node, data={**node.data, "model": model}))
        except ApplicationError:
            return False
        return True

    usable = [model for model in known if runs_on(model)]
    current = {str(node.data.get("model") or default) for node in of_kind}
    if asked:
        first = [asked]
    elif len(current) == 1:
        first = list(current)
    else:
        first = [AS_EACH_NODE]
    return tuple(dict.fromkeys([*first, *usable]))


def picked(model: str | None) -> str | None:
    """A model the approver picked, or None for each node keeping its own."""
    return None if not model or model == AS_EACH_NODE else model


def model_label(key: str) -> str:
    found = models.IMAGE_MODELS.get(key) or models.VIDEO_MODELS.get(key)
    return found.label if found else key


def takes_of(graph: Graph, node: Node) -> list[Output]:
    """A node's takes, oldest first: v1 is the first."""
    return sorted((output for output in graph.outputs if output.node_id == node.id), key=lambda output: output.created_at)


def shown_take(graph: Graph, node: Node) -> UUID | None:
    """The take the node shows: the selected one, else its newest -- as the board does."""
    takes = takes_of(graph, node)
    if node.selected_output_id and any(take.id == node.selected_output_id for take in takes):
        return node.selected_output_id
    return takes[-1].id if takes else None


def labels_of(graph: Graph) -> dict[UUID, str]:
    """A short name for each node: its scene and its place in the row, e.g. 'S03 img2'."""
    sections = {node.id: node for node in graph.nodes if node.kind == NodeKind.SECTION}
    counters: dict[tuple[UUID | None, str], int] = {}
    labels = {}
    for node in sorted(graph.nodes, key=lambda node: (node.y, node.x)):
        section = sections.get(node.section_id) if node.section_id else None
        number = section.data.get("sceneNumber") if section else None
        scene = f"S{number:02d}" if isinstance(number, int) else "--"
        short = {NodeKind.IMAGE_GEN: "img", NodeKind.VIDEO_GEN: "vid", NodeKind.ASSET: "ref"}.get(node.kind, str(node.kind))
        counters[(node.section_id, short)] = counters.get((node.section_id, short), 0) + 1
        labels[node.id] = f"{scene} {short}{counters[(node.section_id, short)]}"
    return labels


def describe(canvas: Canvas, graph: Graph) -> str:
    nodes = {node.id: node for node in graph.nodes}
    labels = labels_of(graph)
    inputs: dict[UUID, list[str]] = {}
    for edge in graph.edges:
        source = nodes[edge.source_id]
        name = source.data.get("name") if source.kind == NodeKind.ASSET else None
        inputs.setdefault(edge.target_id, []).append(
            f"{edge.role} from {labels[source.id]} {source.id}" + (f" ({name})" if name else "")
        )

    lines = [f"Canvas '{canvas.title}' (id {canvas.id}, revision {canvas.revision})"]
    if canvas.style_prompt:
        lines.append(f"Style: {canvas.style_prompt}")
    rows: dict[UUID | None, list[Node]] = {}
    for node in sorted(graph.nodes, key=lambda node: (node.y, node.x)):
        if node.kind != NodeKind.SECTION:
            rows.setdefault(node.section_id, []).append(node)

    def node_line(node: Node) -> list[str]:
        data = node.data
        if node.kind == NodeKind.ASSET:
            line = f"  {labels[node.id]} reference {node.id}: {data.get('name') or data.get('fileId')}"
        elif node.kind == NodeKind.NOTE:
            line = f"  note {node.id}: {str(data.get('text', ''))[:200]}"
        else:
            settings = (
                f"{data.get('model') or models.DEFAULT_IMAGE_MODEL} {data.get('resolution')} x{data.get('count')}"
                if node.kind == NodeKind.IMAGE_GEN
                else f"{data.get('model') or models.DEFAULT_VIDEO_MODEL} {data.get('duration')}s"
                + (" sound" if data.get("sound") else "")
            )
            status = str(node.status) + (f" ({node.error})" if node.error else "")
            numbered = takes_of(graph, node)
            shown = shown_take(graph, node)
            listed = ", ".join(f"v{number}{' (selected)' if take.id == shown else ''}" for number, take in enumerate(numbered, 1))
            line = (
                f"  {labels[node.id]} {node.id}: {status}, {len(numbered)} takes{': ' + listed if listed else ''}, "
                f"{settings}\n    prompt: {str(data.get('prompt', ''))[:300]}"
            )
        result = [line]
        for source in inputs.get(node.id, []):
            result.append(f"    <- {source}")
        return result

    for section in sorted((n for n in graph.nodes if n.kind == NodeKind.SECTION), key=lambda n: (n.y, n.x)):
        data = section.data
        number = data.get("sceneNumber")
        head = f"\n[{'Scene ' + str(number) if number is not None else 'Section'}] {data.get('title', '')} ({section.id})"
        extra = [str(data[key]) for key in ("shotType", "timecode") if data.get(key)]
        if extra:
            head += " · " + " · ".join(extra)
        lines.append(head)
        if data.get("voiceOver"):
            lines.append(f"  VO: {data['voiceOver']}")
        for node in rows.get(section.id, []):
            lines += node_line(node)
    if rows.get(None):
        lines.append("\n[Not in a section]")
        for node in rows[None]:
            lines += node_line(node)
    if len(lines) == 1:
        lines.append("Empty.")
    return "\n".join(lines)


def sheet(tiles: list[tuple[str, bytes]]) -> ToolImage:
    rows = (len(tiles) + SHEET_COLUMNS - 1) // SHEET_COLUMNS
    height = TILE * 9 // 16 + LABEL_HEIGHT
    canvas = Image.new("RGB", (SHEET_COLUMNS * TILE, rows * height), (20, 20, 20))
    draw = ImageDraw.Draw(canvas)
    for index, (label, data) in enumerate(tiles):
        x, y = (index % SHEET_COLUMNS) * TILE, (index // SHEET_COLUMNS) * height
        try:
            with Image.open(io.BytesIO(data)) as picture:
                tile = picture.convert("RGB")
            tile.thumbnail((TILE - 8, height - LABEL_HEIGHT - 8))
            canvas.paste(tile, (x + 4, y + 4))
        except OSError:
            draw.text((x + 8, y + 8), "(cannot show)", fill=(200, 200, 200))
        draw.text((x + 8, y + height - LABEL_HEIGHT + 6), label, fill=(230, 230, 230))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=80)
    return ToolImage(base64=base64.b64encode(out.getvalue()).decode(), mime_type="image/jpeg")
