from pathlib import Path

FOLDER = Path(__file__).parent / "themes"
KEYS = ("blocks", "anime", "neon", "brand")


def guide(theme: str) -> str:
    """The theme's own rules and helpers, then scene plans (sets, people, actions and shots: the
    usual way to make a scene), then the ready-made pieces for writing a page by hand."""
    parts = [FOLDER / f"{theme}.md"] if theme == "brand" else [FOLDER / f"{theme}.md", FOLDER / "plans.md", FOLDER / "pieces.md"]
    return "\n\n".join(part.read_text(encoding="utf-8").rstrip() for part in parts) + "\n"
