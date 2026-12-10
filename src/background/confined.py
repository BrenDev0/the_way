import asyncio
import inspect
from typing import Any

from src.core.exceptions import ValidationError
from src.projects.domain import Project
from src.projects.files import ProjectFiles


class TaskFiles:
    """The files a background worker's tools see: everything can be read, but it writes only
    inside its own task folder. What it makes is copied to the user's folder by the runtime
    when the task succeeds, so a file written anywhere else -- a stub straight into the
    user's project, say -- would be there whether or not the task finished."""

    def __init__(self, inner: ProjectFiles, folder: str) -> None:
        self._inner = inner
        self._folder = folder.strip("/")
        # One model turn runs its tool calls at the same time, and they all share the task's one
        # database session, which cannot do two things at once ("Session is already flushing"):
        # a file operation waits for the one before it.
        self._turn = asyncio.Lock()

    def __getattr__(self, name: str) -> Any:
        found = getattr(self._inner, name)
        if not inspect.iscoroutinefunction(found):
            return found

        async def one_at_a_time(*args: Any, **kwargs: Any) -> Any:
            async with self._turn:
                return await found(*args, **kwargs)

        return one_at_a_time

    async def _inside(self, project: Project, path: str) -> None:
        parts = [part for part in path.replace("\\", "/").split("/") if part not in ("", ".")]
        workspace = await self._inner.workspace()
        if project.id == workspace.id and ".." not in parts and "/".join(parts).startswith(f"{self._folder}/"):
            return
        raise ValidationError(
            message=(
                f"A background task saves only inside its own folder: project '{workspace.name}', "
                f"path '{self._folder}/...'. '{project.name}/{path.strip('/')}' is outside it. Write the "
                "file in the task folder instead; it is copied to the user's folder for you when the "
                "task is done."
            ),
            code="task_write_outside_folder",
        )

    async def write(self, project: Project, path: str, *args: Any, **kwargs: Any) -> Any:
        async with self._turn:
            await self._inside(project, path)
            return await self._inner.write(project, path, *args, **kwargs)

    async def make_folder(self, project: Project, path: str) -> None:
        async with self._turn:
            await self._inside(project, f"{path.strip('/')}/x" if path.strip("/.") == self._folder else path)
            await self._inner.make_folder(project, path)

    async def copy(self, source: Project, source_path: str, target: Project, target_path: str, **kwargs: Any) -> Any:
        async with self._turn:
            await self._inside(target, f"{target_path.strip('/')}/x" if target_path.strip("/.") == self._folder else target_path)
            return await self._inner.copy(source, source_path, target, target_path, **kwargs)

    async def move(self, project: Project, source_path: str, target_path: str) -> str:
        async with self._turn:
            await self._inside(project, source_path)
            await self._inside(project, target_path)
            return await self._inner.move(project, source_path, target_path)

    async def delete(self, project: Project, path: str) -> str:
        async with self._turn:
            await self._inside(project, path)
            return await self._inner.delete(project, path)

    async def create_project(self, name: str) -> Project:
        raise ValidationError(
            message="A background task cannot create projects; save in the task folder.",
            code="task_write_outside_folder",
        )
