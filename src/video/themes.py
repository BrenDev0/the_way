from pathlib import Path

FOLDER = Path(__file__).parent / "themes"
KEYS = ("blocks", "anime", "neon")


def guide(theme: str) -> str:
    """The theme's own rules and helpers, then the ready-made pieces every theme draws in its look."""
    own = (FOLDER / f"{theme}.md").read_text(encoding="utf-8")
    return own.rstrip() + "\n\n" + (FOLDER / "pieces.md").read_text(encoding="utf-8")
