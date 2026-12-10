"""The storyboard: a video planned shot by shot and approved by the user BEFORE it is made.

A video is expensive to change once it exists -- minutes of rendering, or money on fal -- and a
paragraph of summary hides what will really be on screen. So every video starts as a storyboard:
each shot's seconds, what is seen, the camera, the exact words and where they are, the music and
the voice. The user approves it (or asks for changes, which go back to the agent); once approved it
is saved as JSON, and the tools that make video refuse a call that does not match it.
"""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError as SchemaError

from src.projects.config import WORKSPACE_PROJECT

from . import config
from .tool_schemas import CreateStoryboard, DrawStoryboard

# A shot may start a hair after the last one ended; anything more is a gap on screen.
SLACK_SECONDS = 0.05
# A generated clip's length is the model's to round; a code video's is exact.
APPROVED_MARK = "approved_by_user"

THEMES = {"blocks": "Bloques", "anime": "Anime", "neon": "Neón retro", "brand": "Redes sociales"}
KINDS = {"code": "animado, hecho con código", "generated": "generado por IA"}
SHAPES = {
    "9:16": "vertical 9:16", "16:9": "horizontal 16:9", "1:1": "cuadrado 1:1",
    "21:9": "panorámico 21:9", "4:3": "horizontal 4:3", "3:4": "vertical 3:4",
}
PICTURE_TYPES = (".jpg", ".jpeg", ".png")
# The line of a preview that names its picture: the desktop shows the picture in its place.
PICTURE_LINE = "IMAGEN: "


def parse(args: dict[str, Any]) -> CreateStoryboard | str:
    try:
        return CreateStoryboard.model_validate(args)
    except SchemaError as exc:
        wrong = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:6])
        return f"the storyboard is not valid ({wrong}). Fix it and call again."


def _timeline(shots: list[Any], seconds: float | None) -> list[str]:
    found: list[str] = []
    expected = 0.0
    for number, shot in enumerate(shots, start=1):
        if shot.end_seconds <= shot.start_seconds:
            found.append(f"shot {number} ends ({shot.end_seconds:g}s) before it starts ({shot.start_seconds:g}s)")
        if abs(shot.start_seconds - expected) > SLACK_SECONDS:
            where = "the video starts" if number == 1 else f"shot {number - 1} ends"
            found.append(f"shot {number} starts at {shot.start_seconds:g}s but {where} at {expected:g}s")
        expected = shot.end_seconds
    if seconds is not None and abs(expected - seconds) > SLACK_SECONDS:
        found.append(f"the last shot ends at {expected:g}s but the video is {seconds:g}s")
    return found


def problems(args: dict[str, Any]) -> str | None:
    """Why this storyboard cannot be shown to the user as it is, or None."""
    board = parse(args)
    if isinstance(board, str):
        return board
    if not board.path.lower().endswith(".json"):
        return "path must end in .json. Call again with a path like 'storyboard.json'."
    if not board.pictures_path.lower().endswith(PICTURE_TYPES):
        return "pictures_path must be the .jpg sheet DrawStoryboard saved. Draw the storyboard first, then call again."
    found = _timeline(board.shots, board.seconds)
    if board.kind == "generated" and board.theme:
        found.append("a theme is only for a code video; describe the style in `look` for a generated one")
    if board.kind == "code" and board.seconds > 30:
        found.append("a code video is at most 30 s")
    if found:
        return "the storyboard's timeline does not work: " + "; ".join(found) + ". The shots must run back to back from 0 to the end. Fix it and call again."
    spoken = sum(len(line.split()) for line in board.voiceover)
    room = int(max(board.seconds - 0.5, 0) * config.VOICEOVER_WORDS_PER_SECOND)
    if spoken > room:
        return (
            f"the voiceover has {spoken} words but {board.seconds:g} s holds about {room} at a natural pace "
            f"(about {config.VOICEOVER_WORDS_PER_SECOND:g} words a second): cut {spoken - room} words, or make the video longer. "
            "Fix it and call again."
        )
    return None


def picture_problems(args: dict[str, Any]) -> str | None:
    """Why DrawStoryboard cannot draw these shots, or None."""
    try:
        drawing = DrawStoryboard.model_validate(args)
    except SchemaError as exc:
        wrong = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:6])
        return f"the call is not valid ({wrong}). Fix it and call again."
    if not drawing.path.lower().endswith(PICTURE_TYPES):
        return "path must end in .jpg, like 'storyboard.jpg'."
    found = _timeline(drawing.shots, None)
    if drawing.kind == "code" and not (drawing.html or "").strip() and drawing.plan is None:
        found.append("a code video's pictures are drawn from its scene: pass the plan (or html) you will render")
    if drawing.kind == "code" and drawing.shots[-1].end_seconds > 30:
        found.append("a code video is at most 30 s")
    if drawing.kind == "generated":
        empty = [str(n) for n, shot in enumerate(drawing.shots, start=1) if not shot.prompt.strip()]
        if empty:
            found.append(f"every shot of a generated video needs its prompt (missing: shot {', '.join(empty)})")
    if found:
        return "the pictures cannot be drawn: " + "; ".join(found) + ". Fix it and call again."
    return None


def picture_label(number: int, start: float, end: float) -> str:
    # a plain hyphen: the caption font has no en dash
    return f"TOMA {number} · {start:g}-{end:g} s"


def _span(start: float, end: float) -> str:
    return f"{start:g}–{end:g} s"


def preview(**args: Any) -> str:
    """The storyboard as the user reads it to approve it, in Spanish."""
    board = parse(args)
    if isinstance(board, str):
        return board
    lines: list[str] = []
    if board.adjustment_reason:
        lines += [f"CAMBIOS DESDE LA VERSIÓN ANTERIOR: {board.adjustment_reason}", ""]
    head = [f"{board.seconds:g} s", SHAPES.get(board.aspect_ratio, board.aspect_ratio), KINDS[board.kind]]
    if board.theme:
        head.append(f"tema {THEMES.get(board.theme, board.theme)}")
    lines.append(f"GUION · {board.title}")
    lines.append(f"{PICTURE_LINE}{board.project}/{board.pictures_path.strip().strip('/')}")
    lines.append(" · ".join(head))
    if board.brand_name:
        lines.append(f"Marca en pantalla: {board.brand_name}")
    lines.append(f"Estilo: {board.look}")
    lines.append(f"Música: {board.music or 'ninguna'}")
    lines.append(
        "Locución: " + (" / ".join(f"«{line}»" for line in board.voiceover) if board.voiceover else "ninguna")
    )
    for number, shot in enumerate(board.shots, start=1):
        lines += ["", f"TOMA {number} · {_span(shot.start_seconds, shot.end_seconds)}", f"  {shot.shows}", f"  Cámara: {shot.camera}"]
        for text in shot.on_screen_text:
            lines.append(f"  Texto: {text}")
        if shot.sound:
            lines.append(f"  Sonido: {shot.sound}")
    lines += ["", "Nada se genera hasta que apruebes este guion. Si quieres cambios, escríbelos abajo."]
    return "\n".join(lines)


def shown(project: str, path: str) -> str:
    """A file as the user is told about it. The workspace behind a background task is not theirs to
    browse, so only the file's name is given for it."""
    return path.strip("/").rsplit("/", 1)[-1] if project == WORKSPACE_PROJECT else path


def at(project: str, path: str) -> str:
    """Where a file goes, for an approval line: the project and path, or just the name when it is in the workspace."""
    return f"({shown(project, path)})" if project == WORKSPACE_PROJECT else f"en {project}: {path}"


def describe(project: str, path: str = "storyboard.json", title: str = "", **_: Any) -> str:
    return f"aprobar el guion del video «{title}»" + ("" if project == WORKSPACE_PROJECT else f" en {project}: {path}")


def document(args: dict[str, Any]) -> dict[str, Any]:
    board = parse(args)
    assert not isinstance(board, str)  # checked before the user was asked
    saved = board.model_dump(exclude={"project", "path", "adjustment_reason"})
    return {APPROVED_MARK: True, "approved_at": datetime.now(UTC).isoformat(timespec="seconds"), **saved}


def markdown(args: dict[str, Any]) -> str:
    shown = preview(**{**args, "adjustment_reason": None})
    shown = "\n".join(
        f"Imágenes: {line.removeprefix(PICTURE_LINE)}" if line.startswith(PICTURE_LINE) else line
        for line in shown.split("\n")
    )
    return shown.replace(
        "\nNada se genera hasta que apruebes este guion. Si quieres cambios, escríbelos abajo.", ""
    ) + "\n\n(Aprobado por el usuario.)\n"


def read(data: bytes) -> dict[str, Any] | str:
    """An approved storyboard from its saved bytes, or why it cannot be used."""
    try:
        board = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "that file is not a storyboard CreateStoryboard saved"
    if not isinstance(board, dict) or board.get(APPROVED_MARK) is not True or not board.get("shots"):
        return "that storyboard was never approved by the user: make one with CreateStoryboard first"
    return board


def mismatch_code(board: dict[str, Any], seconds: float, aspect_ratio: str, theme: str | None) -> str | None:
    found = []
    if board.get("kind") != "code":
        found.append("the storyboard is for a generated video, not one drawn with code")
    if abs(float(board.get("seconds", 0)) - float(seconds)) > SLACK_SECONDS:
        found.append(f"it is {board.get('seconds'):g} s long and this call asks for {seconds:g} s")
    if board.get("aspect_ratio") != aspect_ratio:
        found.append(f"it is {board.get('aspect_ratio')} and this call asks for {aspect_ratio}")
    if (board.get("theme") or None) != (theme or None):
        found.append(f"its theme is {board.get('theme') or 'none'} and this call asks for {theme or 'none'}")
    if not found:
        return None
    return (
        "this does not match the storyboard the user approved: " + "; ".join(found) + ". Make the video "
        "the storyboard describes. If it truly has to change, make a new storyboard with CreateStoryboard "
        "(the user approves the change) and use that one."
    )


def mismatch_generated(board: dict[str, Any], aspect_ratio: str | None, shots: list[int]) -> str | None:
    found = []
    count = len(board.get("shots") or [])
    if board.get("kind") != "generated":
        found.append("the storyboard is for a video drawn with code: use RenderCodeVideo for it")
    if aspect_ratio and board.get("aspect_ratio") != aspect_ratio:
        found.append(f"it is {board.get('aspect_ratio')} and this clip is asked as {aspect_ratio}")
    wrong = [number for number in shots if not 1 <= int(number) <= count]
    if wrong:
        found.append(f"it has shots 1-{count}, not {', '.join(map(str, wrong))}")
    if not found:
        return None
    return (
        "this does not match the storyboard the user approved: " + "; ".join(found) + ". Make the clips "
        "the storyboard describes, or make a new storyboard with CreateStoryboard for the user to approve."
    )


def shot_lines(board: dict[str, Any], shots: list[int]) -> str:
    """The approved shots a call makes, for its own approval: the user sees what it was meant to be."""
    listed = board.get("shots") or []
    out = []
    for number in shots:
        if 1 <= int(number) <= len(listed):
            shot = listed[int(number) - 1]
            out.append(f"Toma {number} ({_span(shot['start_seconds'], shot['end_seconds'])}): {shot['shows']}")
    return "\n".join(out)


def at_second(board: dict[str, Any], second: float) -> int:
    """The shot number on screen at that second."""
    for number, shot in enumerate(board.get("shots") or [], start=1):
        if shot["start_seconds"] - SLACK_SECONDS <= second < shot["end_seconds"]:
            return number
    return len(board.get("shots") or [])
