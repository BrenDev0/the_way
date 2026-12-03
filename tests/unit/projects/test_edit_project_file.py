from types import SimpleNamespace
from uuid import uuid4

import pytest
from helpers import FakeBucketStore, make_tool_ports

from src.assistants.context import ToolContext
from src.projects import config
from src.projects import tools as project_tools


class Files:
    def __init__(self, name, data):
        self.name, self.data, self.written = name, data, None

    async def project(self, name):
        return SimpleNamespace(name=name)

    async def read_bytes(self, project, path):
        return SimpleNamespace(name=self.name), self.data

    async def write(self, project, path, content, overwrite=False):
        self.written = content
        return SimpleNamespace(size_bytes=len(content))


def tools(files):
    ctx = ToolContext(
        should_stop=None, files=files, ports=make_tool_ports(), organization_id=uuid4(), user_id=uuid4(),  # type: ignore[arg-type]
        user_role="member", bucket_store=FakeBucketStore(), credentials={}, llm_factory=None,  # type: ignore[arg-type]
    )
    return project_tools.build(ctx)


async def edit(files, old, new, **kwargs):
    return await tools(files)["EditProjectFile"].handler(project="P", path=files.name, old_string=old, new_string=new, **kwargs)


async def test_an_edit_changes_only_the_text_it_names():
    files = Files("a.md", b"# Title\n\nOne.\n\nTwo.\n")

    await edit(files, "One.", "Uno.")

    assert files.written == b"# Title\n\nUno.\n\nTwo.\n"


async def test_a_windows_file_keeps_its_line_endings():
    files = Files("a.md", b"one\r\ntwo\r\nthree\r\n")

    await edit(files, "two", "dos")

    assert files.written == b"one\r\ndos\r\nthree\r\n"


async def test_a_file_with_a_byte_order_mark_keeps_it():
    files = Files("a.csv", "﻿nombre,edad\nAna,3\n".encode())

    await edit(files, "Ana", "Eva")

    assert files.written == "﻿nombre,edad\nEva,3\n".encode()


async def test_a_file_in_an_old_encoding_is_not_converted():
    files = Files("a.txt", "caf\xe9 uno\n".encode("cp1252"))

    await edit(files, "uno", "dos")

    assert files.written == "caf\xe9 dos\n".encode("cp1252")


async def test_text_the_old_encoding_cannot_hold_moves_the_file_to_utf8():
    files = Files("a.txt", "caf\xe9 uno\n".encode("cp1252"))

    await edit(files, "uno", "✓")

    assert files.written == "caf\xe9 ✓\n".encode()


@pytest.mark.parametrize("name", ["informe.docx", "informe.pdf", "datos.xlsx"])
async def test_a_document_is_never_overwritten_with_its_own_text(name):
    files = Files(name, b"PK\x03\x04 not really")

    with pytest.raises(ValueError, match="replace the document with plain text"):
        await edit(files, "a", "b")

    assert files.written is None


async def test_an_empty_old_string_is_refused():
    files = Files("a.md", b"abc")

    with pytest.raises(ValueError, match="old_string is empty"):
        await edit(files, "", "x", replace_all=True)

    assert files.written is None


async def test_a_long_file_is_read_in_pages_that_say_they_are_partial(monkeypatch):
    monkeypatch.setattr(config, "MAX_TOOL_READ_CHARS", 10)
    files = Files("a.md", b"0123456789abcdefghijXYZ")
    read = tools(files)["ReadProjectFile"].handler

    first = await read(project="P", path="a.md")
    second = await read(project="P", path="a.md", start=10)
    last = await read(project="P", path="a.md", start=20)

    assert first.startswith("0123456789") and "NOT the whole file" in first and "start=10" in first
    assert second.startswith("abcdefghij") and "start=20" in second
    assert last.startswith("XYZ") and "end of file" in last and "NOT" not in last


async def test_a_short_file_comes_back_whole_and_unmarked():
    files = Files("a.md", b"short")

    assert await tools(files)["ReadProjectFile"].handler(project="P", path="a.md") == "short"
