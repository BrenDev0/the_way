import json
import re
from pathlib import Path

from . import config

_META_REFRESH = re.compile(r"<meta\b[^>]*http-equiv\s*=\s*[\"']?\s*refresh\b[^>]*>", re.IGNORECASE)
_HEAD = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_HTML = re.compile(r"<html\b[^>]*>", re.IGNORECASE)


class SceneError(ValueError):
    """The scene page does not work; the message says what the page did, for the agent."""


def import_map(theme: str | None) -> str:
    imports = {"three": config.THREE_URL}
    if theme:
        imports["theme"] = f"{config.THEME_BASE}{theme}.js"
    return f'<script type="importmap">{json.dumps({"imports": imports})}</script>'


def prepare(html: str, theme: str | None = None) -> str:
    html = _META_REFRESH.sub("", html)
    tag = import_map(theme)
    for opening in (_HEAD, _HTML):
        if found := opening.search(html):
            return html[: found.end()] + tag + html[found.end():]
    return tag + html


def library(url: str) -> Path | None:
    """The bundled file a scene may load: Three.js, or a theme's own module and its helpers."""
    if url == config.THREE_URL:
        return config.THREE_FILE
    if not url.startswith(config.THEME_BASE):
        return None
    file = config.THEME_DIR / url.removeprefix(config.THEME_BASE)
    return file if file.is_file() and file.parent == config.THEME_DIR else None
