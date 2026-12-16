"""Where things go on a board, so the agent never deals in coordinates.

A scene is a row, read left to right the way the team lays out a board today: the scene's
label, its reference images, the images generated from them, and the clip animated from the
chosen image. Rows stack by scene, and a heading row starts each block of the script.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from .domain import Graph, Node, NodeKind
from .ops import DEFAULT_SIZES

GAP = 40.0
ROW_GAP = 80.0
BLOCK_HEIGHT = 100.0
BLOCK_WIDTH = 1200.0
LABEL_X = 0.0


@dataclass
class SceneImage:
    prompt: str
    # ids of asset nodes on the canvas, made for the scene's reference files
    references: list[UUID] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneVideo:
    prompt: str
    # which of the scene's images the clip starts from
    start_from: int = 0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Scene:
    title: str
    number: int | None = None
    block: str | None = None
    shot_type: str | None = None
    voice_over: str | None = None
    timecode: str | None = None
    # asset nodes (existing or added in the same batch) the row shows at its start
    references: list[UUID] = field(default_factory=list)
    images: list[SceneImage] = field(default_factory=list)
    video: SceneVideo | None = None


def bottom(graph: Graph) -> float:
    """Where new rows start: below everything already on the board."""
    if not graph.nodes:
        return 0.0
    return max(node.y + node.h for node in graph.nodes) + ROW_GAP


def scene_ops(
    scenes: list[Scene], top: float, last_block: str | None = None, new_assets: dict[UUID, dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """The ops that add the scenes as rows from `top` down, and the ids made for each
    scene (section, images, video), keyed by scene index.

    `new_assets` are asset nodes to add, by the id the scenes refer to them by, with their
    data; each is placed in the first row that uses it."""
    pending = dict(new_assets or {})
    ops: list[dict[str, Any]] = []
    made: dict[str, list[str]] = {}
    y = top
    block = last_block
    image_w, image_h = DEFAULT_SIZES[NodeKind.IMAGE_GEN]
    asset_w, asset_h = DEFAULT_SIZES[NodeKind.ASSET]
    label_w, _ = DEFAULT_SIZES[NodeKind.SECTION]

    for index, scene in enumerate(scenes):
        if scene.block and scene.block != block:
            block = scene.block
            ops.append({
                "op": "add_node", "id": str(uuid4()), "kind": "section", "x": LABEL_X, "y": y,
                "w": BLOCK_WIDTH, "h": BLOCK_HEIGHT, "data": {"title": block, "block": block},
            })
            y += BLOCK_HEIGHT + GAP

        row_h = max(image_h, asset_h)
        section_id = str(uuid4())
        ops.append({
            "op": "add_node", "id": section_id, "kind": "section", "x": LABEL_X, "y": y, "w": label_w, "h": row_h,
            "data": {
                "title": scene.title, "block": scene.block, "sceneNumber": scene.number,
                "shotType": scene.shot_type, "voiceOver": scene.voice_over, "timecode": scene.timecode,
            },
        })
        ids = [section_id]
        x = LABEL_X + label_w + GAP

        # the scene's references, then any an image has of its own, each once on the board
        for reference in [*scene.references, *(ref for image in scene.images for ref in image.references)]:
            if reference in pending:
                ops.append({
                    "op": "add_node", "id": str(reference), "kind": "asset", "sectionId": section_id,
                    "x": x, "y": y, "data": pending.pop(reference),
                })
                x += asset_w + GAP

        image_ids = []
        for image in scene.images:
            image_id = str(uuid4())
            ops.append({
                "op": "add_node", "id": image_id, "kind": "image_gen", "sectionId": section_id, "x": x, "y": y,
                "data": {**image.data, "prompt": image.prompt},
            })
            for reference in image.references or scene.references:
                ops.append({"op": "add_edge", "sourceId": str(reference), "targetId": image_id})
            image_ids.append(image_id)
            x += image_w + GAP
        ids += image_ids

        if scene.video is not None:
            video_id = str(uuid4())
            ops.append({
                "op": "add_node", "id": video_id, "kind": "video_gen", "sectionId": section_id, "x": x, "y": y,
                "data": {**scene.video.data, "prompt": scene.video.prompt},
            })
            if image_ids:
                start = image_ids[min(max(scene.video.start_from, 0), len(image_ids) - 1)]
                ops.append({"op": "add_edge", "sourceId": start, "targetId": video_id, "role": "start_frame"})
            ids.append(video_id)

        made[str(index)] = ids
        y += row_h + ROW_GAP
    return ops, made


def arrange_ops(graph: Graph) -> list[dict[str, Any]]:
    """Lays the whole board out again in scene rows: sections in the order they are on the
    board, each row's nodes left to right as they were. Nodes in no section
    go in rows of their own at the bottom. Connections are untouched."""
    sections = [node for node in graph.nodes if node.kind == NodeKind.SECTION]
    members: dict[UUID, list[Node]] = {section.id: [] for section in sections}
    loose: list[Node] = []
    for node in graph.nodes:
        if node.kind == NodeKind.SECTION:
            continue
        if node.section_id in members:
            members[node.section_id].append(node)  # type: ignore[index]
        else:
            loose.append(node)

    # rows keep the order a person sees them in: top to bottom
    ordered = sorted(sections, key=lambda section: (section.y, section.x))
    ops: list[dict[str, Any]] = []
    y = 0.0
    for section in ordered:
        row = sorted(members[section.id], key=lambda node: node.x)
        is_heading = not row and section.data.get("sceneNumber") is None and section.w >= BLOCK_WIDTH
        ops.append({"op": "update_node", "id": str(section.id), "x": LABEL_X, "y": y})
        height = section.h
        x = LABEL_X + section.w + GAP
        for node in row:
            ops.append({"op": "update_node", "id": str(node.id), "x": x, "y": y})
            x += node.w + GAP
            height = max(height, node.h)
        y += height + (GAP if is_heading else ROW_GAP)

    x = LABEL_X
    row_h = 0.0
    for node in loose:
        if x > BLOCK_WIDTH * 2:
            x, y = LABEL_X, y + row_h + ROW_GAP
            row_h = 0.0
        ops.append({"op": "update_node", "id": str(node.id), "x": x, "y": y})
        x += node.w + GAP
        row_h = max(row_h, node.h)
    return ops
