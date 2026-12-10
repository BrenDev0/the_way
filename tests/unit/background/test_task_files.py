from types import SimpleNamespace

import pytest

from src.background.confined import TaskFiles
from src.core.exceptions import ValidationError

WORKSPACE = SimpleNamespace(id="ws", name=".the_way")
ZOOM = SimpleNamespace(id="zoom", name="zoom")
FOLDER = "tasks/investigar-tiktok-0aa82484"


class Inner:
    def __init__(self):
        self.calls = []

    async def workspace(self):
        return WORKSPACE

    async def write(self, project, path, content, **kwargs):
        self.calls.append(("write", project.name, path))
        return "written"

    async def make_folder(self, project, path):
        self.calls.append(("make_folder", project.name, path))

    async def delete(self, project, path):
        self.calls.append(("delete", project.name, path))
        return path

    async def read_bytes(self, project, path):
        return "bytes"


def files():
    inner = Inner()
    return TaskFiles(inner, FOLDER), inner


async def test_a_worker_writes_inside_its_task_folder():
    task_files, inner = files()

    assert await task_files.write(WORKSPACE, f"{FOLDER}/informe.md", b"x") == "written"
    assert await task_files.write(WORKSPACE, f"/{FOLDER}/notes/fuentes.md", b"x") == "written"
    assert inner.calls == [("write", ".the_way", f"{FOLDER}/informe.md"), ("write", ".the_way", f"/{FOLDER}/notes/fuentes.md")]


async def test_a_stub_written_straight_into_the_users_project_is_refused():
    task_files, inner = files()

    with pytest.raises(ValidationError) as refused:
        await task_files.write(ZOOM, "informe.md", b"Borrador inicial en preparacion")

    assert "outside it" in refused.value.message and FOLDER in refused.value.message
    assert inner.calls == []


@pytest.mark.parametrize("path", ["informe.md", "tasks/otra-tarea-1234/informe.md", f"{FOLDER}/../otra/informe.md", FOLDER])
async def test_the_workspace_outside_the_task_folder_is_refused_too(path):
    task_files, inner = files()

    with pytest.raises(ValidationError):
        await task_files.write(WORKSPACE, path, b"x")

    assert inner.calls == []


async def test_deleting_and_moving_outside_the_folder_are_refused():
    task_files, inner = files()

    with pytest.raises(ValidationError):
        await task_files.delete(ZOOM, "informe.md")
    with pytest.raises(ValidationError):
        await task_files.move(WORKSPACE, f"{FOLDER}/a.md", "tasks/otra-1234/a.md")

    assert inner.calls == []


async def test_the_task_folder_itself_can_be_made_and_reading_is_free():
    task_files, inner = files()

    await task_files.make_folder(WORKSPACE, FOLDER)
    assert await task_files.read_bytes(ZOOM, "informe.md") == "bytes"
    assert inner.calls == [("make_folder", ".the_way", FOLDER)]


async def test_a_worker_cannot_create_projects():
    task_files, _ = files()

    with pytest.raises(ValidationError):
        await task_files.create_project("zoom")


async def test_file_operations_made_at_the_same_time_wait_for_each_other():
    import asyncio

    class OneAtATime(Inner):
        def __init__(self):
            super().__init__()
            self.busy = 0
            self.overlapped = False

        async def _work(self):
            self.busy += 1
            self.overlapped = self.overlapped or self.busy > 1
            await asyncio.sleep(0.01)
            self.busy -= 1

        async def write(self, project, path, content, **kwargs):
            await self._work()
            return "written"

        async def read_bytes(self, project, path):
            await self._work()
            return "bytes"

        async def delete(self, project, path):
            await self._work()
            return path

    inner = OneAtATime()
    task_files = TaskFiles(inner, FOLDER)

    await asyncio.gather(
        task_files.write(WORKSPACE, f"{FOLDER}/a.md", b"x"),
        task_files.write(WORKSPACE, f"{FOLDER}/b.md", b"x"),
        task_files.read_bytes(ZOOM, "c.md"),
        task_files.delete(WORKSPACE, f"{FOLDER}/a.md"),
    )

    assert inner.overlapped is False
