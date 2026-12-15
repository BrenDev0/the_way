"""Subtitles: the words of a voice, a few at a time at the bottom of the clip, each group on screen
while it is being said. Most social video is watched with the sound off, so a voiced video
carries its words in writing too."""

import math

from . import overlay

MAX_WORDS = 6
MAX_CHARS = 30
SENTENCE_END = (".", "!", "?", ";", ":", "…")
# an app draws its buttons and caption over the bottom of a vertical video
VERTICAL_LIFT = 0.22
WIDE_LIFT = 0.04


def _balanced(words: list[str]) -> list[list[str]]:
    """A run of words as groups of about the same length, none past the limits."""
    count = max(1, math.ceil(len(words) / MAX_WORDS))
    while count < len(words):
        size = math.ceil(len(words) / count)
        groups = [words[i:i + size] for i in range(0, len(words), size)]
        if all(len(" ".join(group)) <= MAX_CHARS for group in groups):
            return groups
        count += 1
    return [[word] for word in words]


def split(text: str) -> list[str]:
    """One line of speech as groups of a few words: each sentence apart, a long one in even parts."""
    sentences: list[list[str]] = [[]]
    for word in text.split():
        sentences[-1].append(word)
        if word.endswith(SENTENCE_END):
            sentences.append([])
    return [" ".join(group) for sentence in sentences if sentence for group in _balanced(sentence)]


def cards(lines: list[tuple[str, float, float]]) -> list[overlay.Card]:
    """The groups of each (text, start, end) line, one after another, sharing the line's seconds in
    proportion to their letters."""
    out: list[overlay.Card] = []
    for text, start, end in lines:
        pieces = split(text)
        if not pieces or end <= start:
            continue
        weight = sum(len(piece) for piece in pieces)
        at = start
        for number, piece in enumerate(pieces, start=1):
            until = end if number == len(pieces) else at + (end - start) * len(piece) / weight
            out.append(overlay.Card(piece, at, until, "bottom"))
            at = until
    return out


def style_for(info: overlay.VideoInfo, color: str = "white", box: str | None = "black") -> overlay.Style:
    lift = VERTICAL_LIFT if info.height > info.width else WIDE_LIFT
    return overlay.Style(
        size=max(18, round(min(info.width, info.height) * 0.052)), color=color, font="sans-bold", box=box,
        box_opacity=0.55, max_width=0.92, fade=0.08, lift=round(info.height * lift),
    )


async def burn(
    data: bytes, lines: list[tuple[str, float, float]], color: str = "white", box: str | None = "black"
) -> tuple[bytes, overlay.VideoInfo, int]:
    """The clip with the lines written on it, and how many groups of words that made."""
    made = cards(lines)
    if not made:
        raise overlay.OverlayError("there are no words to write: every line needs text and an end after its start")
    info = await overlay.probe_bytes(data)
    result, _ = await overlay.burn_text(data, made, style_for(info, color, box))
    return result, info, len(made)
