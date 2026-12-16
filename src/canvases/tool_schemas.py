from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import config, models

CANVAS_ID = "The canvas's id, as OpenCanvas or ListCanvases gave it."
IMAGE_MODEL = (
    f"Image model: {models.NANO_BANANA_PRO} (the default: best quality, takes reference images, $0.15 an "
    f"image), {models.NANO_BANANA} (cheap drafts, takes references, about $0.04) or {models.NANO_BANANA_21} "
    "(no reference images at all). Leave empty for the default."
)
VIDEO_MODEL = "Video model: kling-3 (the default, what the team uses), kling-4 or seedance-2.5. Empty for the default."
REFERENCES = (
    "Reference image files as paths in the canvas's project ('refs/dron-01.jpg'), or ids of asset nodes "
    "already on the canvas. Each file becomes one asset node, shared by every scene that names it."
)

Resolution = Literal["1K", "2K", "4K"]
Aspect = Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]


class ListCanvases(BaseModel):
    """List the user's video canvases: their ids, titles and projects."""


class OpenCanvas(BaseModel):
    """Open a video canvas in a window on the user's screen, making it if there is none
    with that title yet. Do this first for any storyboard, scene board or video built from
    images: the user watches the canvas fill in as you work. Then build it with BuildScenes."""

    project: str = Field(
        description="The project its files go in, exactly as ListProjects shows it. Reference images "
        "you put on the canvas must be files of this project."
    )
    title: str = Field(min_length=1, max_length=config.MAX_TITLE_CHARS, description="The video's name.")
    style: str = Field(
        default="",
        max_length=config.MAX_STYLE_PROMPT_CHARS,
        description="For a new canvas: the visual direction added to every generation's prompt -- "
        "palette, typography, lens, light, mood. Change it later with SetCanvasStyle.",
    )


class ReadCanvas(BaseModel):
    """Read a canvas: its scenes in order, every node with its id, prompt, settings, status
    and numbered takes (v1, v2...; the selected one marked), and what is connected to what.
    With look=true you also get contact sheets of the takes, each labelled like
    'S01 img1 v2' and the selected one with a check mark, to judge the images themselves and
    compare a node's takes. Read before changing a board the user may have edited by hand."""

    canvas_id: str = Field(description=CANVAS_ID)
    look: bool = Field(default=False, description="Also show the takes, as contact sheets.")
    node_ids: list[str] = Field(
        default_factory=list,
        description="With look: only these nodes, every take of each. Without it, every take "
        "when they fit, else only the selected ones.",
    )


class SelectCanvasTake(BaseModel):
    """Choose which of a node's takes is the one shown, exported and passed on to the
    nodes it feeds (a clip starts from its start frame's selected take). The user can also
    choose on the board."""

    canvas_id: str = Field(description=CANVAS_ID)
    node_id: str = Field(description="The node, by the id ReadCanvas shows.")
    take: int = Field(ge=1, description="The take's number, as ReadCanvas shows it: 1 for v1.")


class SceneImageSpec(BaseModel):
    # a misspelt field is an error to fix, not a detail silently lost
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        max_length=config.MAX_PROMPT_CHARS,
        description="Everything the image must show: subject, framing, lens, light, time of day. "
        "Write it in English; the canvas's style is added on its own.",
    )
    references: list[str] = Field(
        default_factory=list,
        description="This image's own references, if it should not use all of the scene's. " + REFERENCES,
    )
    model: str = Field(default="", description=IMAGE_MODEL)
    resolution: Resolution = "2K"
    aspect: Aspect = "16:9"
    count: int = Field(default=1, ge=1, le=config.MAX_IMAGES_PER_NODE, description="Takes made per generation.")


class SceneVideoSpec(BaseModel):
    # a misspelt field is an error to fix, not a detail silently lost
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        max_length=config.MAX_PROMPT_CHARS,
        description="The movement: camera, subject, pace. The clip starts from one of the scene's images.",
    )
    start_from: int = Field(default=0, ge=0, description="Which of the scene's images it starts from, from 0.")
    model: str = Field(default="", description=VIDEO_MODEL)
    duration: int = Field(default=5, ge=config.MIN_VIDEO_SECONDS, le=config.MAX_VIDEO_SECONDS)
    sound: bool = Field(default=False, description="The model's own sound. Costs more; the voice-over is made apart.")


class SceneSpec(BaseModel):
    # a misspelt field is an error to fix, not a detail silently lost
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=config.MAX_TITLE_CHARS, description="Short, as the script names the shot.")
    number: int | None = Field(default=None, ge=0, description="The scene's number in the script.")
    block: str | None = Field(default=None, description="The script's block, e.g. 'BLOQUE 03 — Google Earth'.")
    shot_type: str | None = Field(default=None, description="DRON, EN EL LUGAR, MAESTRA...")
    voice_over: str | None = Field(default=None, description="The voice-over line it goes under, word for word.")
    timecode: str | None = Field(default=None, description="Where it falls in the voice-over, e.g. '0:00-0:05'.")
    references: list[str] = Field(default_factory=list, description=REFERENCES)
    images: list[SceneImageSpec] = Field(default_factory=list, max_length=12)
    video: SceneVideoSpec | None = None


class BuildScenes(BaseModel):
    """Add scenes to a canvas as rows -- each scene's label, reference images, image nodes
    and clip, connected -- below what is already there. Turn a whole script into one call.
    Nothing is generated: it builds the board for the user to review. Generate afterwards
    with GenerateCanvasNodes."""

    canvas_id: str = Field(description=CANVAS_ID)
    scenes: list[SceneSpec] = Field(min_length=1, max_length=200)


class EditCanvas(BaseModel):
    """Change a canvas with a batch of edits, applied whole or not at all, by the ids
    ReadCanvas shows. Ops, as JSON objects:
      {"op":"update_node","id":ID,"data":{"prompt":"..."}}  -- data is merged; also x, y, w, h,
          and sectionId (a section's id, or null to take it out)
      {"op":"add_node","kind":"image_gen|video_gen|section|note|asset","sectionId":ID,"data":{...}}
      {"op":"delete_node","id":ID}
      {"op":"add_edge","sourceId":ID,"targetId":ID,"role":"reference|start_frame|end_frame"}
      {"op":"delete_edge","id":ID}
    A reference goes into an image node; a start or end frame into a video node. To move
    finished clips into a section of their own, add the section, set each clip's sectionId,
    then ArrangeCanvas: connections are kept."""

    canvas_id: str = Field(description=CANVAS_ID)
    ops: list[dict[str, Any]] = Field(min_length=1, max_length=config.MAX_OPS_PER_BATCH)


class ArrangeCanvas(BaseModel):
    """Lay the canvas out again in tidy scene rows, keeping every connection. Use after
    edits that moved nodes between sections."""

    canvas_id: str = Field(description=CANVAS_ID)


class SetCanvasStyle(BaseModel):
    """Set the canvas's visual direction, added to every generation's prompt from now on.
    Takes already made keep the style they were made with."""

    canvas_id: str = Field(description=CANVAS_ID)
    style: str = Field(max_length=config.MAX_STYLE_PROMPT_CHARS)


class GenerateCanvasNodes(BaseModel):
    """Generate the images or clips of the given nodes. The user approves first, and picks
    the image and clip models there. The nodes run in the background, up to four at a time,
    and the canvas shows each result as it arrives -- do not wait for them. A clip can only
    run once the image it starts from has a take, so generate images first, then clips."""

    canvas_id: str = Field(description=CANVAS_ID)
    node_ids: list[str] = Field(min_length=1, max_length=500)
    image_model: str | None = Field(
        default=None,
        description="Leave it out: the user picks it when approving. Set it only when the user "
        "named the model; it replaces the model of every image node in the batch.",
    )
    video_model: str | None = Field(
        default=None,
        description="As image_model, for the clip nodes.",
    )
