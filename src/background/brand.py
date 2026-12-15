"""The brand a task is for, put in front of the worker before it makes anything.

The page builder has always been handed the brand's pack; a picture or a clip was not, so it
came out in whatever look its prompt happened to describe. Here the pack is read once, when
the task starts, and turned into what a picture, a clip and the words laid on them need:
the colours by hex, the look described in identity.md, the tone in voice.md and the logos.
"""

import re
from collections.abc import Iterable

from src.assistants.context import ToolContext
from src.brand_kits.domain import BrandKit
from src.core.exceptions import ApplicationError
from src.html_pages import brand as packs
from src.projects.domain import ProjectFile

# "Brand: SLS" on a line of its own -- the conversation writes it into the instructions
_NAMED = re.compile(r"^\s*(?:brand|marca)\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)

# The colours a picture or clip uses, by what they are for, from the tokens every pack shares.
COLOURS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Accent (the brand's own colour)", ("--brand",)),
    ("Soft accent", ("--brand-dim", "--tint")),
    ("Light ground", ("--paper",)),
    ("Surface", ("--surface",)),
    ("Text on a light ground", ("--fg",)),
    ("Dark ground", ("--ink",)),
    ("Text on a dark ground", ("--fg-inv",)),
)


def pick(instructions: str, folders: Iterable[str]) -> tuple[str | None, str | None]:
    """The brand folder the task is for, and a note when it named one the library lacks.

    A "Brand:" line decides. Without one, a folder named as a whole word in the instructions
    is taken -- but only when exactly one is: a task that names two brands, or none, gets none
    rather than the wrong one."""
    held = list(folders)
    by_name = {folder.lower(): folder for folder in held}
    named = _NAMED.search(instructions)
    if named:
        wanted = named.group(1).strip().strip("'\"`.")
        found = by_name.get(wanted.lower())
        if found:
            return found, None
        return None, (
            f"The task names the brand '{wanted}', but the library has no folder by that name "
            f"(brand folders: {', '.join(held) or 'none'}). Do not guess a look for it: say so in the report."
        )
    mentioned = [
        folder for folder in held if re.search(rf"(?<![\w-]){re.escape(folder)}(?![\w-])", instructions, re.IGNORECASE)
    ]
    return (mentioned[0], None) if len(mentioned) == 1 else (None, None)


def render(brand: str, library: str, tokens_css: str | None, identity: str | None, voice: str | None, logos: list[str]) -> str:
    tokens = packs.parse_tokens(tokens_css or "")
    colours = [(role, packs._first(tokens, names)) for role, names in COLOURS]
    colours = [(role, value) for role, value in colours if value]
    accent = packs._first(tokens, ("--brand",))
    on_dark = packs._first(tokens, ("--fg-inv", "--paper"))
    dark = packs._first(tokens, ("--ink",))

    sections = [
        f"=== BRAND: {brand} (binding for every picture, clip and word this task makes) ===",
        f"This task is for {brand}. Everything you make must look and sound like this brand; "
        "a result in a generic look is wrong even if it is well made. Use the values below "
        "exactly and never invent one the pack does not give.",
    ]
    if colours:
        sections += ["", "Colours:"] + [f"- {role}: {value}" for role, value in colours]
    else:
        sections += ["", "The pack gives no colours (no tokens.css): take the palette from identity.md only."]

    fonts = [(role, packs._first(tokens, names)) for role, names in packs.FONT_ROLES]
    fonts = [(role, value) for role, value in fonts if value]
    if fonts:
        sections += ["", "Typefaces (a page uses them; text on a video or image has only sans, sans-bold "
                     "or serif -- take the closest):"] + [f"- {role}: {value}" for role, value in fonts]

    sections += [
        "",
        "A VIDEO OR IMAGE PROMPT carries the look in words, taken from identity.md: the palette "
        "by colour (\"deep navy and warm amber\"), the setting, the light, the people, the mood "
        "and the camera style. Never the brand's name, a logo or any lettering -- those are added "
        "afterwards with the real files and exact text.",
    ]
    if accent or on_dark:
        text = on_dark or "white"
        box = accent or dark or "black"
        sections.append(
            f"TEXT ON A VIDEO OR IMAGE (AddTextToVideo, AddTextToImage): color '{text}' on a box "
            f"'{box}', unless identity.md sets text another way. Check it reads; if it does not, "
            f"use the brand's dark ground{f' {dark}' if dark else ''} for the box instead."
        )
    if voice:
        sections.append("WORDS -- captions, titles, voiceover lines -- follow voice.md, and its forbidden words never appear.")

    if logos:
        sections += ["", "Logos (lay one on with AddLogoToVideo or OverlayImage; identity.md says which goes on which ground):"]
        sections += [f"- project:{library}/{path}" for path in logos]
    else:
        sections += ["", "The pack has no logo file: leave the logo out and say so in the report."]

    if identity:
        sections += ["", "--- identity.md ---", packs._clip(identity)]
    else:
        sections += ["", "The pack has no identity.md: the colours above are all there is of the look; say so in the report."]
    if voice:
        sections += ["", "--- voice.md ---", packs._clip(voice)]
    return "\n".join(sections)


def render_kit(kit: BrandKit) -> str:
    """The organization's saved brand as the worker's brand section: for a social video the plan's own
    brand fields, for any picture or clip the colours, the words and the logo."""
    sections = [
        f"=== BRAND: {kit.name} (the organization's saved brand kit; binding for every picture, clip and word this task makes) ===",
        f"This task is for {kit.name}. Everything you make must look and sound like this brand. Use the values "
        "below exactly and never invent one the kit does not give.",
        "",
        "Colours:",
        f"- Background: {kit.background}",
        f"- Text on that background: {kit.text}",
        f"- Accent (the brand's own colour): {kit.accent}",
        "",
        f"Typeface: {kit.font} (text on a video or image has only sans, sans-bold or serif: take the closest).",
        f"Look: {kit.look} (bold = heavy type and diagonal slabs, soft = rounded shapes, clean = light weight).",
        "",
        "A VIDEO OR IMAGE PROMPT carries the look in words: the palette by colour, the setting, the light, the people, "
        "the mood and the camera style. Never the brand's name, a logo or any lettering -- those are added afterwards "
        "with the real file and exact text.",
        f"TEXT ON A VIDEO OR IMAGE (AddTextToVideo, AddTextToImage): color '{kit.text}' on a box '{kit.background}'.",
        f"A MOTION PLAN (theme brand): brand.name \"{kit.name}\", brand.colors background {kit.background}, text {kit.text}, "
        f"accent {kit.accent}, brand.font \"{kit.font}\", look \"{kit.look}\"" + (f", brand.logo \"project:{kit.logo_path}\"." if kit.logo_path else "."),
    ]
    if kit.voice:
        sections += ["", "HOW THE BRAND SPEAKS -- captions, titles, voiceover lines; what it never says never appears:", kit.voice]
    if kit.cta:
        sections += ["", f"Its usual call to action, when the task gives none: {kit.cta}"]
    if kit.logo_path:
        sections += ["", f"Logo (lay it on with AddLogoToVideo or OverlayImage): project:{kit.logo_path}"]
    else:
        sections += ["", "The kit has no logo file: leave the logo out and say so in the report; write the name in the brand's font."]
    return "\n".join(sections)


async def brand_context(context: ToolContext, instructions: str) -> str:
    """The brand section of the worker's prompt, or "" when the task is for no brand.

    A pack the task names in the library decides. Without one, the organization's saved brand kit is
    the brand -- unless the task names another brand the library lacks, which is said, not guessed."""
    section = await _pack_context(context, instructions)
    if section.startswith("=== BRAND"):
        return section
    kit = await context.ports.get_brand_kit_fn(context.organization_id)
    if kit is None:
        return section
    named = _NAMED.search(instructions)
    if named and named.group(1).strip().strip("'\"`.").lower() != kit.name.lower():
        return section
    return render_kit(kit)


async def _pack_context(context: ToolContext, instructions: str) -> str:
    library = await context.ports.get_library_fn(context.organization_id)
    if library is None:
        return ""
    files = context.files
    tree = await files.tree(library)
    folders = sorted({path.split("/", 1)[0] for path, _entry in tree if "/" in path}, key=str.lower)
    brand, note = pick(instructions, folders)
    if brand is None:
        return note or ""

    async def text_of(path: str) -> str | None:
        try:
            _entry, content = await files.read_bytes(library, path)
        except ApplicationError:
            return None
        return content.decode("utf-8", errors="replace")

    return render(
        brand,
        library.name,
        await text_of(f"{brand}/tokens.css"),
        await text_of(f"{brand}/identity.md"),
        await text_of(f"{brand}/voice.md"),
        packs.logo_paths(brand, [path for path, entry in tree if isinstance(entry, ProjectFile)]),
    )
