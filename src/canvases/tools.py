"""The agent's canvas tools: open a board, build it from a script, read it, change it,
and generate its images and clips.

Every change is committed and published as the call ends (CanvasAccess), so the user sees
the board change in its window while the agent works. Only generating spends money, and
only it asks the user first.
"""

import base64
import io
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from PIL import Image, ImageDraw

from src.assistants.context import ToolContext
from src.core.exceptions import ApplicationError
from src.core.tools.domain import Tool, ToolImage, ToolOutput
from src.projects.domain import Project

from . import generation, layout, models, use_cases
from . import ops as canvas_ops
from .domain import Canvas, Graph, Node, NodeKind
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
    # each GenerateCanvasNodes call's batch as its check found it; costs are recorded on the
    # takes but never shown to the user
    # before the user is asked, so the approval can show it
    estimates: dict[tuple[str, tuple[str, ...]], generation.Estimate] = {}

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

    async def read_canvas(canvas_id: str, look: bool = False) -> str | ToolOutput:
        async with access.session() as store:
            canvas, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
        text = describe(canvas, graph)
        if not look:
            return text
        sheets = await contact_sheets(graph)
        if not sheets:
            return text + "\n\n(No node has a chosen take to show yet.)"
        return ToolOutput(text=text, images=tuple(sheets))

    async def contact_sheets(graph: Graph) -> list[ToolImage]:
        outputs = {output.id: output for output in graph.outputs}
        labels = labels_of(graph)
        tiles: list[tuple[str, bytes]] = []
        for node in graph.nodes:
            take = outputs.get(node.selected_output_id) if node.selected_output_id else None
            if take is None:
                continue
            found = await files.bytes_of(take.thumb_file_id or take.file_id)
            if found is not None:
                tiles.append((labels[node.id], found[0]))
        sheets = []
        for start in range(0, min(len(tiles), SHEET_TILES * MAX_SHEETS), SHEET_TILES):
            sheets.append(sheet(tiles[start : start + SHEET_TILES]))
        return sheets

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

    async def set_canvas_style(canvas_id: str, style: str) -> str:
        async with access.session() as store:
            canvas, change = await use_cases.update_canvas(store, owner, UUID(canvas_id), style_prompt=style)
        await access.publish(canvas, change)
        return "Style set. Generations from now on use it; takes already made keep theirs."

    def _key(canvas_id: str, node_ids: Sequence[str]) -> tuple[str, tuple[str, ...]]:
        return canvas_id, tuple(node_ids)

    async def check_generate(canvas_id: str, node_ids: list[str]) -> str | None:
        """Refuses a batch that cannot run before the user is asked."""
        try:
            ids = [UUID(node_id) for node_id in node_ids]
            async with access.session() as store:
                _, graph = await use_cases.snapshot(store, owner, UUID(canvas_id))
            nodes = {node.id: node for node in graph.nodes}
            estimate = generation.Estimate()
            for node_id in dict.fromkeys(ids):
                if node_id not in nodes:
                    return f"There is no node {node_id} on this canvas."
                cost = generation.check(graph, nodes[node_id])
                estimate.nodes += 1
                if cost is None:
                    estimate.unpriced += 1
                else:
                    estimate.total_usd += cost
        except (ValueError, ApplicationError) as exc:
            return str(exc)
        estimates[_key(canvas_id, node_ids)] = estimate
        return None

    def preview_generate(canvas_id: str, node_ids: list[str]) -> str:
        estimate = estimates.get(_key(canvas_id, node_ids))
        if estimate is None:
            return f"Generate {len(node_ids)} nodes."
        return f"Generate {estimate.nodes} node{'' if estimate.nodes == 1 else 's'}."

    def describe_generate(canvas_id: str, node_ids: list[str]) -> str:
        return f"generate {len(node_ids)} canvas node{'' if len(node_ids) == 1 else 's'}"

    async def generate_canvas_nodes(canvas_id: str, node_ids: list[str]) -> str:
        async with access.session() as store:
            canvas, change, estimate = await generation.queue(
                store, owner, UUID(canvas_id), [UUID(node_id) for node_id in node_ids]
            )
        await access.publish(canvas, change)
        await access.enqueue(canvas.id, [node.id for node in change.nodes_upserted])
        estimates.pop(_key(canvas_id, node_ids), None)
        return (
            f"{estimate.nodes} nodes queued. They run in the background and appear on the "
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
        GenerateCanvasNodes.__name__: Tool(
            schema=GenerateCanvasNodes,
            handler=generate_canvas_nodes,
            requires_approval=True,
            always_ask=True,
            check=check_generate,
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
    takes: dict[UUID, int] = {}
    for output in graph.outputs:
        takes[output.node_id] = takes.get(output.node_id, 0) + 1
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
            line = (
                f"  {labels[node.id]} {node.id}: {status}, {takes.get(node.id, 0)} takes, {settings}\n"
                f"    prompt: {str(data.get('prompt', ''))[:300]}"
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
