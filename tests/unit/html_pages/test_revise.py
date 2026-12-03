from types import SimpleNamespace
from uuid import uuid4

from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import ToolContext
from src.core.agents.runner import AssistantRun
from src.core.exceptions import NotFoundError
from src.html_pages import config, tools
from src.html_pages.prompt import REVISER_PROMPT
from src.html_pages.tool_schemas import BuildHtmlPage
from src.projects.domain import ProjectFile

PAGE = "\n".join(f"<p>line {number}</p>" for number in range(1, 21)).encode()


class Files:
    def __init__(self):
        self.pages = {"informe.html": PAGE}
        self.copied = []

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def read_bytes(self, project, path):
        if path not in self.pages:
            raise NotFoundError("no such file")
        return SimpleNamespace(name=path), self.pages[path]

    async def copy(self, source, source_path, target, target_path, replace=False):
        self.copied.append((source_path, target_path))
        self.pages[target_path] = self.pages[source_path]
        return 1, target_path

    async def entry(self, project, path):
        found = ProjectFile.__new__(ProjectFile)
        object.__setattr__(found, "size_bytes", len(self.pages.get(path, b"")))
        return found if path in self.pages else None


def build(files, edit, passes):
    async def llm_factory(models, temperature):
        passes.append(("llm", models))
        return object()

    ctx = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=llm_factory,  # type: ignore[arg-type]
    )
    return tools.build(ctx, renderer=object())[BuildHtmlPage.__name__].handler  # type: ignore[arg-type]


def runner(files, passes, edit):
    async def run(llm, executor, messages, max_iterations):
        passes.append(("run", None, messages))
        edit()
        return AssistantRun(text="Removed the third paragraph.", finished=True)

    return run


async def test_a_page_is_changed_in_place_without_a_design_pass(monkeypatch):
    files, passes = Files(), []

    def edit():
        files.pages["informe.html"] = PAGE.replace(b"<p>line 3</p>\n", b"")

    monkeypatch.setattr(tools, "run_assistant", runner(files, passes, edit))
    handler = build(files, edit, passes)

    result = await handler(
        project="Borradores", output_path="informe.html", page_type="report",
        brief="Remove the third paragraph.", revise_path="informe.html",
    )

    runs = [step for step in passes if step[0] == "run"]
    assert len(runs) == 1  # one pass, the editor's: no art direction
    system, user = runs[0][2]
    assert system["content"] == REVISER_PROMPT
    assert "Remove the third paragraph." in user["content"] and "Page to change: informe.html" in user["content"]
    assert files.copied == []
    assert "Of the original 20 lines, 19 are untouched (95%)" in result
    assert "Removed the third paragraph." in result


async def test_a_page_that_was_rebuilt_shows_how_little_of_it_was_kept(monkeypatch):
    files, passes = Files(), []

    def rebuild():
        files.pages["informe.html"] = b"<h1>All new</h1>\n<p>nothing is left</p>"

    monkeypatch.setattr(tools, "run_assistant", runner(files, passes, rebuild))

    result = await build(files, rebuild, passes)(
        project="Borradores", output_path="informe.html", page_type="report", brief="x", revise_path="informe.html"
    )

    assert "0 are untouched (0%)" in result


async def test_a_revision_that_changes_nothing_says_so(monkeypatch):
    files, passes = Files(), []
    monkeypatch.setattr(tools, "run_assistant", runner(files, passes, lambda: None))

    result = await build(files, lambda: None, passes)(
        project="Borradores", output_path="informe.html", page_type="report", brief="x", revise_path="informe.html"
    )

    assert "IDENTICAL to the original: no change was made" in result


async def test_a_revision_to_another_path_copies_the_original_first(monkeypatch):
    files, passes = Files(), []
    monkeypatch.setattr(tools, "run_assistant", runner(files, passes, lambda: None))

    await build(files, lambda: None, passes)(
        project="Borradores", output_path="informe-v2.html", page_type="report", brief="x", revise_path="informe.html"
    )

    assert files.copied == [("informe.html", "informe-v2.html")]


async def test_a_page_that_is_not_there_is_a_message(monkeypatch):
    files, passes = Files(), []
    monkeypatch.setattr(tools, "run_assistant", runner(files, passes, lambda: None))

    result = await build(files, lambda: None, passes)(
        project="Borradores", output_path="nope.html", page_type="report", brief="x", revise_path="nope.html"
    )

    assert result.startswith("No page was changed: cannot read Borradores/nope.html")
    assert not [step for step in passes if step[0] == "run"]


def test_the_editor_cannot_write_a_page_from_scratch():
    assert "WriteProjectFile" not in config.REVISER_TOOLS and "EditProjectFile" in config.REVISER_TOOLS
    assert "revise_path" in BuildHtmlPage.model_fields
