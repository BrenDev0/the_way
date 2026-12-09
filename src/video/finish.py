"""What an approved storyboard still asks for when a worker says it is done.

A worker can finish with the picture made and the sound forgotten -- the storyboard says
"Música: clásica" and the delivered .mp4 has no audio track at all. The storyboard is what the
user approved, so before a task ends its folder is checked against it, and a worker that left a
step out is sent back to do it.
"""

import logging
from typing import Any

from src.core.exceptions import ApplicationError
from src.projects.domain import ProjectFile

from . import config, overlay, storyboard

logger = logging.getLogger(__name__)


async def missing_sound(files: Any, folder: str) -> str | None:
    """The music or voice an approved storyboard in `folder` (of the workspace) asks for when no
    video there has any sound, as an instruction for the worker; None when nothing is missing."""
    try:
        workspace = await files.workspace()
        entries = await files.tree(workspace)
    except ApplicationError:
        return None
    prefix = f"{folder.strip('/')}/"
    inside = [(path, entry) for path, entry in entries if path.startswith(prefix) and isinstance(entry, ProjectFile)]
    wanted: list[str] = []
    for path, _ in inside:
        if not path.lower().endswith(".json"):
            continue
        try:
            _, data = await files.read_bytes(workspace, path, limit=1024 * 1024)
        except ApplicationError:
            continue
        board = storyboard.read(data)
        if not isinstance(board, dict):
            continue
        if board.get("voiceover"):
            wanted.append("the voiceover lines (AddVoiceoverToVideo)")
        if board.get("music"):
            wanted.append(f"the music '{board['music']}' (AddMusicToVideo, LAST)")
    if not wanted:
        return None
    videos = [path for path, _ in inside if path.lower().endswith((".mp4", ".mov"))]
    if not videos:
        return None  # no video was made: the report already has to say so
    for path in videos:
        try:
            _, data = await files.read_bytes(workspace, path, limit=config.MAX_VIDEO_BYTES)
            if (await overlay.probe_bytes(data)).audio:
                return None
        except (ApplicationError, ValueError) as exc:
            logger.warning("Could not check the sound of %s: %s", path, exc)
            return None  # cannot tell: do not hold the task back on a guess
    return (
        "NOT FINISHED: the storyboard the user approved asks for " + " and ".join(wanted) + ", and no video "
        "in your task folder has any sound. Add it now to the final video (save it with the final name, "
        "overwrite=true), then finish. Only if the user refused that step, or the tool said it cannot be done, "
        "finish without it -- and say so plainly in your report."
    )
