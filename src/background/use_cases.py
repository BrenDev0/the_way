import re
from collections.abc import Sequence
from uuid import UUID

from src.core.exceptions import ApplicationError, NotFoundError
from src.projects import config as projects_config
from src.projects.domain import Folder, ProjectFile
from src.projects.files import ProjectFiles

from . import config
from .domain import BackgroundTask, TaskStatus
from .ports import GetTaskForUserFn, ListTasksForUserFn

# A run reports failure by returning, not raising. The result starts with this so the
# assistant relaying it cannot mistake an unfinished task for a finished one.
FAILURE_MARKER = "TASK FAILED"

# A task the user stopped. Said in its result, which the conversation is told next turn, so the
# agent knows what happened and what it can do about it.
STOPPED_MARKER = "TASK STOPPED BY THE USER"

# Added to a stopped run when the user lets it carry on.
TASK_RESUMED = (
    "The user stopped this task and has now told you to carry on. Continue from exactly where "
    "you stopped: what you already made is in the task folder, so do not redo it."
)


def paused_result(produced: str, reason: str, detail: str, resumable: bool = True) -> str:
    carry_on = (
        "Nothing is lost: the run is kept exactly where it stopped. Once the cause is fixed (the "
        "limit has passed, credit added, the key replaced), call ResumeBackgroundTask with this "
        "task's id -- do not start it again from scratch."
        if resumable
        else "Its place could not be kept, so it cannot be resumed; to redo it, start a new task."
    )
    said = f"{reason}: {detail}" if detail else reason
    return (
        f"TASK PAUSED -- the AI provider could not be reached ({said}). \n{produced}\nIt is not "
        f"complete and nothing was delivered. {carry_on}"
    )


def stopped_result(produced: str, resumable: bool = True) -> str:
    carry_on = (
        "It keeps its place: if the user wants it to carry on, call ResumeBackgroundTask with "
        "this task's id -- do not start it again from scratch."
        if resumable
        else "Its place could not be kept, so it cannot be resumed; to redo it, start a new task."
    )
    return (
        f"{STOPPED_MARKER} -- they pressed Stop before it finished. \n{produced}\nIt is not "
        f"complete and nothing was delivered. {carry_on}"
    )


# Injected on the turn a task's result is first relayed. Both forms carry the same
# verified output; only the first asks for it to be reported, and only the second is kept
# in the conversation -- left as a live notice, it would be announced again every turn.
TASK_NOTICE = (
    "A background task finished while the user was away from this conversation. The "
    "result below is the worker's complete, verified output. Report it in THIS reply and "
    "nowhere else: do not extend, embellish, or substitute your own content, and if the "
    "result does not contain the requested deliverable, say so plainly.\n{news}"
)

# Heads the notice when the server opened the turn itself to report a finished task:
# the user did not write it and is not waiting on a question.
AUTOMATIC = (
    "[Automatic message from the system, not from the user: a background task you started "
    "has finished. Tell the user about it now, in their language, without waiting to be "
    "asked -- briefly, with what was produced and where it is. Do not ask a question unless "
    "the result needs a decision from them.]"
)

TASK_RELAYED = (
    "[already reported to the user -- do not announce this again] A background task "
    "finished earlier and its result was passed on. Kept only so you can refer back to "
    "the file paths in it:\n{news}"
)


# Heads a task's instructions when the assistant named the skills it falls under. Kept in
# the instructions themselves, so a resumed or re-read task carries it too.
SKILLS_TO_FOLLOW = (
    "SKILLS TO FOLLOW. Before anything else, read each of these in full with ReadSkill "
    "(and the reference files they send you to), then do the task the way they say. Where "
    "a skill asks for someone's decision, the answer is in the task below; if it is not, "
    "do not invent one -- mark it [TK] and say so in your report.\n{skills}"
)


def with_skills(instructions: str, skills: Sequence[str]) -> str:
    listed = "\n".join(f"- {name}" for name in skills)
    return f"{SKILLS_TO_FOLLOW.format(skills=listed)}\n\n{instructions}"


# Heads the list of files a revision starts from. They are copied into the task folder byte for
# byte before the worker begins, so it changes them in place instead of writing them out again.
REVISION_HEADER = (
    "THIS IS A REVISION. The files below are the ones to change. They are already in your task folder, "
    "exactly as the user has them, under their own names. Change them in place with EditProjectFile, one "
    "small replacement per requested change (read a file first, all of it, page by page if it is long). "
    "Do not write them again from scratch -- not with WriteProjectFile, not with BuildHtmlPage, not by "
    "regenerating an image -- and change nothing the user did not ask to change: every other word, "
    "number, section, style and file stays exactly as it is. If a requested change cannot be made as an "
    "edit, say so in your report rather than rebuilding the file.\n"
    "Files to revise:\n{files}"
)
_REVISED_LINE = re.compile(r"^- (.+)$", re.MULTILINE)


def with_revision(instructions: str, names: Sequence[str]) -> str:
    listed = "\n".join(f"- {name}" for name in names)
    return f"{REVISION_HEADER.format(files=listed)}\n\n{instructions}"


def revised_names(instructions: str) -> frozenset[str]:
    """The names of the files a task was started to revise, read back from its instructions."""
    head, found, rest = instructions.partition("Files to revise:\n")
    if not found or not head.startswith("THIS IS A REVISION."):
        return frozenset()
    block = rest.split("\n\n", 1)[0]
    return frozenset(match.group(1).strip() for match in _REVISED_LINE.finditer(block))


def _not_found() -> NotFoundError:
    return NotFoundError(message="Background task not found", code="background_task_not_found")


def task_path(task: BackgroundTask) -> str:
    return f"{config.TASKS_FOLDER}/{task.folder}"


def delivery_target(task: BackgroundTask) -> tuple[str, str] | None:
    """Where the finished files go: the folder the user named, or for work sent to the
    drafts project, a folder of the task's own -- so one draft never lands on another."""
    if not task.deliver_project:
        return None
    if task.deliver_path and task.deliver_path.strip("/."):
        return task.deliver_project, task.deliver_path
    if task.deliver_project.strip().lower() == projects_config.DRAFTS_PROJECT.lower():
        return task.deliver_project, task.folder
    return task.deliver_project, "."


async def get_task(
    task_id: UUID, user_id: UUID, get_task_for_user_fn: GetTaskForUserFn
) -> BackgroundTask:
    task = await get_task_for_user_fn(task_id, user_id)
    if task is None:
        raise _not_found()
    return task


async def list_tasks(
    user_id: UUID, list_tasks_for_user_fn: ListTasksForUserFn
) -> Sequence[BackgroundTask]:
    return await list_tasks_for_user_fn(user_id)


def news(tasks: Sequence[BackgroundTask]) -> str:
    return "\n".join(
        f"[{task.id}] {task.description} -- {task.status}: {task.result}" for task in tasks
    )


async def produced(files: ProjectFiles, task: BackgroundTask) -> str:
    """What is actually in the task folder. The worker's own report is not evidence a
    file exists; this is -- and it lists paths relative to the folder, so a worker that
    wrapped everything in a stray subfolder shows up as one."""
    prefix = f"{task_path(task)}/"
    try:
        workspace = await files.workspace()
        entries = await files.tree(workspace)
    except ApplicationError:
        entries = []

    found = sorted(
        path[len(prefix) :]
        for path, entry in entries
        if path.startswith(prefix) and not isinstance(entry, Folder)
    )
    if not found:
        return f"NO FILES were written to .the_way/{prefix}."
    return f"Files in .the_way/{prefix}: {', '.join(found)}."


def _same_name(a: str, b: str) -> bool:
    """Folder names compared the way a person would: 'client_report', 'client-report' and
    'Client Report' are all the same folder."""
    squashed = [re.sub(r"[^a-z0-9]+", "", name.lower()) for name in (a, b)]
    return squashed[0] == squashed[1] != ""


async def deliver(
    files: ProjectFiles, task: BackgroundTask, project_name: str, destination: str
) -> str:
    """Copy a task's output into a folder the user can reach.

    Copy, not move: the task folder stays as the record of what was produced, so a delivery
    can be repeated. Done by the runtime rather than by a model -- the bytes never pass
    through anyone's context, so what lands is exactly what the worker wrote.

    A worker told its output is going to 'dashboard' often creates dashboard/ inside its
    own folder, which would deliver as dashboard/dashboard/. When the whole task folder is
    one directory named after the destination, only its contents are copied.
    """
    workspace = await files.workspace()
    target = await files.project(project_name)

    root = task_path(task)
    destination_name = destination.strip("/").split("/")[-1] if destination.strip("/.") else ""
    for _ in range(3):  # dashboard/dashboard/dashboard has been seen in the wild
        contents = await files.contents(workspace, root)
        only = (*contents.folders, *contents.files)
        if len(only) == 1 and isinstance(only[0], Folder) and _same_name(only[0].name, destination_name):
            root = f"{root}/{only[0].name}"
        else:
            break

    contents = await files.contents(workspace, root)
    children: list[Folder | ProjectFile] = [*contents.folders, *contents.files]
    if not children:
        return f"Nothing to deliver -- .the_way/{task_path(task)}/ is empty."

    if destination.strip("/."):
        await files.make_folder(target, destination)

    declared = revised_names(task.instructions)
    delivered, replaced, kept = [], [], []
    for child in children:
        place = f"{destination.strip('/')}/{child.name}" if destination.strip("/.") else child.name
        try:
            existing = await files.entry(target, place)
        except NotFoundError:
            existing = None
        # A task started to revise named files may replace only those: anything else of the
        # same name it made on the way is not what the user asked to change.
        if declared and existing is not None and child.name not in declared:
            kept.append(place)
            continue
        # a revision lands on the file it revises -- that is what delivering it means
        count, landed = await files.copy(workspace, f"{root}/{child.name}", target, destination, replace=True)
        delivered.append(f"{landed} ({count} file{'' if count == 1 else 's'})")
        if existing is not None:
            replaced.append(place)

    unwrapped = (
        "" if root == task_path(task)
        else f" (dropped the redundant {root[len(task_path(task)) + 1:]}/ level the worker added)"
    )
    report = f"Delivered to {target.name}/{destination.strip('/') or '.'}{unwrapped}: {', '.join(delivered)}"
    report += f"\nThe original stays in .the_way/{task_path(task)}/."
    if replaced:
        report += (
            f"\nThis REPLACED what was already in {target.name}: {', '.join(replaced)}. Tell the user "
            "that file was overwritten -- if it came from another task, give each task its own folder."
        )
    if kept:
        report += (
            f"\nNOT delivered: the task was only to revise {', '.join(sorted(declared))}, and "
            f"{', '.join(kept)} already exist there, so they were left untouched. The task's own "
            f"version is in .the_way/{task_path(task)}/ if the user wants it."
        )
    return report


def reports_incomplete(report: str) -> bool:
    """The worker's own verdict, on the first line of its report: RESULT: INCOMPLETE when
    the main thing asked for was not made. Without it a task that wrote a note saying the
    edit failed counted as done -- a green check over a failure. A report with no verdict
    line is taken as complete, as before."""
    first = next((line for line in report.splitlines() if line.strip()), "")
    verdict = first.strip().strip("*").strip().lower()
    return verdict.startswith("result:") and verdict.removeprefix("result:").strip().startswith("incomplete")


def status_of(result: str) -> TaskStatus:
    return TaskStatus.FAILED if result.startswith(FAILURE_MARKER) else TaskStatus.DONE
