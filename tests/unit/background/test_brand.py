from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from src.background.brand import brand_context, pick, render
from src.core.exceptions import NotFoundError
from src.projects.domain import FileStatus, ProjectFile

TOKENS = """
:root {
  --brand: #0057B8;
  --paper: #FAF7F2;
  --fg: #1A1A1A;
  --ink: #0B1F3A;
  --fg-inv: #FFFFFF;
  --font-dsp: "Montserrat";
}
"""


def a_file(name: str) -> ProjectFile:
    now = datetime.now(UTC)
    return ProjectFile(uuid4(), uuid4(), None, name, "text/plain", 1, FileStatus.READY, None, now, now)


class FakeLibrary:
    def __init__(self, files: dict[str, str]):
        self.files = files

    async def tree(self, library):
        return [(path, a_file(path.rsplit("/", 1)[-1])) for path in self.files]

    async def read_bytes(self, library, path):
        if path not in self.files:
            raise NotFoundError(f"no {path}")
        return None, self.files[path].encode()


def context(files: dict[str, str] | None, library_name: str = "Biblioteca"):
    async def get_library(_organization_id):
        return None if files is None else SimpleNamespace(name=library_name)

    return SimpleNamespace(
        organization_id=uuid4(),
        ports=SimpleNamespace(get_library_fn=get_library),
        files=FakeLibrary(files or {}),
    )


def test_a_brand_line_decides_which_pack_the_task_gets():
    assert pick("Promo de diciembre.\nBrand: sls\n", ["SLS", "XST"]) == ("SLS", None)
    assert pick("Marca: XST", ["SLS", "XST"]) == ("XST", None)


def test_a_brand_line_the_library_lacks_is_said_not_guessed():
    brand, note = pick("Brand: ACME", ["SLS", "XST"])
    assert brand is None and "ACME" in note and "SLS, XST" in note


def test_without_a_brand_line_one_named_brand_is_taken_and_two_or_none_are_not():
    assert pick("Make promo-mes-sls-vertical-9s.mp4 for SLS", ["SLS", "XST"]) == ("SLS", None)
    assert pick("A clip for SLS and XST together", ["SLS", "XST"]) == (None, None)
    assert pick("A clip of a sunset", ["SLS", "XST"]) == (None, None)
    # a brand's name inside another word is not a mention
    assert pick("a slsx clip", ["SLS"]) == (None, None)


def test_the_brand_section_gives_hex_colours_text_colours_the_look_and_the_logos():
    section = render(
        "SLS", "Biblioteca", TOKENS, "Warm, human, natural light.", "Tú, cercano. Prohibido: barato.",
        ["SLS/logo/sls-white.png"],
    )

    assert "=== BRAND: SLS" in section
    assert "Accent (the brand's own colour): #0057B8" in section
    assert "color '#FFFFFF' on a box '#0057B8'" in section
    assert "Headings: \"Montserrat\"" in section
    assert "project:Biblioteca/SLS/logo/sls-white.png" in section
    assert "Warm, human, natural light." in section and "Prohibido: barato." in section
    assert "Never the brand's name, a logo or any lettering" in section


def test_a_pack_with_nothing_but_a_name_says_what_is_missing():
    section = render("SLS", "Biblioteca", None, None, None, [])

    assert "gives no colours" in section and "has no logo file" in section and "has no identity.md" in section


async def test_a_task_for_a_brand_is_given_its_pack_from_the_library():
    files = {
        "SLS/tokens.css": TOKENS,
        "SLS/identity.md": "Warm, human, natural light.",
        "SLS/logo/sls.png": "png",
        "XST/tokens.css": ":root { --brand: #FF0000; }",
    }

    section = await brand_context(context(files), "Video vertical de 9s.\nBrand: SLS")

    assert "=== BRAND: SLS" in section and "#0057B8" in section and "#FF0000" not in section
    assert "project:Biblioteca/SLS/logo/sls.png" in section
    assert "voice.md" not in section


async def test_no_library_or_no_brand_means_no_section():
    assert await brand_context(context(None), "Brand: SLS") == ""
    assert await brand_context(context({"SLS/tokens.css": TOKENS}), "A clip of a sunset") == ""
