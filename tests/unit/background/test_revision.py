from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import ToolContext
from src.background import tools as background_tools
from src.background import use_cases
from src.background.domain import BackgroundTask, TaskStatus
from src.core.exceptions import NotFoundError
from src.projects.domain import Folder, ProjectFile


def task(instructions="Change the price.", deliver_project="Borradores", deliver_path="informes"):
    now = datetime.now(UTC)
    return BackgroundTask(
        id=uuid4(), organization_id=uuid4(), user_id=uuid4(), conversation_id=None, description="Cambiar precio",
        instructions=instructions, folder="cambiar-precio-1234", deliver_project=deliver_project,
        deliver_path=deliver_path, status=TaskStatus.RUNNING, result=None, reported=False, created_at=now, updated_at=now,
    )


def test_the_files_to_revise_are_read_back_from_the_instructions():
    text = use_cases.with_revision("Change the price to 40.", ["informe.html", "logo.png"])

    assert text.startswith("THIS IS A REVISION.")
    assert use_cases.revised_names(text) == {"informe.html", "logo.png"}
    assert text.endswith("Change the price to 40.")


def test_skills_wrapped_inside_a_revision_do_not_hide_it():
    text = use_cases.with_revision(use_cases.with_skills("Change the price.", ["landing-pages"]), ["a.html"])

    assert use_cases.revised_names(text) == {"a.html"}


@pytest.mark.parametrize("text", ["Build a report.", "- informe.html\n- other", "Files to revise:\n- a.html"])
def test_an_ordinary_task_revises_nothing(text):
    assert use_cases.revised_names(text) == frozenset()


class Tree:
    """A workspace task folder and a user's project, enough for deliver()."""

    def __init__(self, made, there):
        self.made, self.there, self.copied = made, set(there), []
        self.workspace_project = SimpleNamespace(name=".the_way")

    async def workspace(self):
        return self.workspace_project

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def contents(self, project, path):
        files = [ProjectFile.__new__(ProjectFile) for _ in self.made]
        for entry, name in zip(files, self.made, strict=True):
            object.__setattr__(entry, "name", name)
        return SimpleNamespace(folders=[], files=files)

    async def make_folder(self, project, path):
        pass

    async def entry(self, project, path):
        if path in self.there:
            return object()
        raise NotFoundError("none")

    async def copy(self, source, source_path, target, target_path, replace=False):
        self.copied.append(source_path.rsplit("/", 1)[-1])
        return 1, f"{target_path}/{source_path.rsplit('/', 1)[-1]}"


async def test_a_revision_replaces_the_files_it_was_started_for_and_leaves_the_others():
    files = Tree(["informe.html", "foto.png"], there={"informes/informe.html", "informes/foto.png"})
    revising = task(use_cases.with_revision("Change the price.", ["informe.html"]))

    report = await use_cases.deliver(files, revising, "Borradores", "informes")

    assert files.copied == ["informe.html"]
    assert "REPLACED what was already in Borradores: informes/informe.html" in report
    assert "NOT delivered" in report and "informes/foto.png" in report and "left untouched" in report


async def test_a_new_file_from_a_revision_is_delivered():
    files = Tree(["informe.html", "grafico.png"], there={"informes/informe.html"})
    revising = task(use_cases.with_revision("Add a chart.", ["informe.html"]))

    report = await use_cases.deliver(files, revising, "Borradores", "informes")

    assert files.copied == ["informe.html", "grafico.png"] and "NOT delivered" not in report


async def test_a_task_that_revises_nothing_replaces_as_before():
    files = Tree(["informe.html"], there={"informes/informe.html"})

    report = await use_cases.deliver(files, task(), "Borradores", "informes")

    assert files.copied == ["informe.html"] and "REPLACED" in report


class Source:
    """The user's files, enough for StartBackgroundTask to seed a revision."""

    def __init__(self, present):
        self.present, self.copied, self.folders = set(present), [], []
        self.workspace_project = SimpleNamespace(name=".the_way")

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def entry(self, project, path):
        if f"{project.name}/{path}" in self.present:
            entry = Folder.__new__(Folder)
            object.__setattr__(entry, "name", path.rsplit("/", 1)[-1])
            return entry
        raise NotFoundError("no such file")

    async def workspace(self):
        return self.workspace_project

    async def make_folder(self, project, path):
        self.folders.append((project.name, path))

    async def copy(self, source, source_path, target, target_path, replace=False):
        self.copied.append((source.name, source_path, target.name, target_path, replace))
        return 1, target_path


def start_tool(files, created):
    async def create_task_fn(create):
        created.append(create)
        found = task(create.instructions, create.deliver_project, create.deliver_path)
        return found

    ctx = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(create_task_fn=create_task_fn), organization_id=uuid4(),  # type: ignore[arg-type]
        user_id=uuid4(), user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    queued = []

    async def enqueue(task_id):
        queued.append(task_id)

    return background_tools.build(ctx, enqueue)["StartBackgroundTask"].handler, queued


async def test_a_revision_starts_from_the_file_itself_and_goes_back_beside_it():
    files, created = Source({"Borradores/informes/informe.html"}), []
    start, queued = start_tool(files, created)

    reply = await start(
        description="Cambiar precio", instructions="Change the price to 40.", revises=["project:Borradores/informes/informe.html"]
    )

    assert files.copied == [("Borradores", "informes/informe.html", ".the_way", "tasks/cambiar-precio-1234", True)]
    assert created[0].deliver_project == "Borradores" and created[0].deliver_path == "informes"
    assert use_cases.revised_names(created[0].instructions) == {"informe.html"}
    assert queued and "Started background task" in reply


async def test_a_revision_of_a_file_that_is_not_there_starts_nothing():
    files, created = Source(set()), []
    start, queued = start_tool(files, created)

    reply = await start(description="x", instructions="y", revises=["project:Borradores/informe.html"])

    assert reply.startswith("No task was started: cannot revise") and created == [] and queued == []


async def test_a_video_does_not_start_until_the_user_has_chosen_its_options_in_the_form():
    files, created = Source(set()), []
    start, queued = start_tool(files, created)

    for words in ("Crea un reel de TikTok sobre el descuento de diciembre", "Make a video about our offer", "Haz el guion y el video"):
        reply = await start(description="Video", instructions=words)
        assert reply.startswith("No task was started") and "OpenVideoForm" in reply

    assert created == [] and queued == []

    form = "Tipo de video: animado, hecho con código\nQué debe mostrar: una oferta"
    assert "Started background task" in await start(description="Video", instructions=form)
    assert "Started background task" in await start(description="Resumen", instructions="Summarize the quarterly numbers")
    assert "Started background task" in await start(description="Informe", instructions="Analiza el video de ayer y resume sus puntos")


async def test_changing_an_existing_video_needs_no_form():
    files, created = Source({"Borradores/v.mp4"}), []
    start, queued = start_tool(files, created)

    reply = await start(description="Música", instructions="Add music to the video", revises=["project:Borradores/v.mp4"])

    assert "Started background task" in reply
