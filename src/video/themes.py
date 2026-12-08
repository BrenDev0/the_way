from pathlib import Path

FOLDER = Path(__file__).parent / "themes"
KEYS = ("blocks", "anime", "neon")


def guide(theme: str) -> str:
    return (FOLDER / f"{theme}.md").read_text(encoding="utf-8")
