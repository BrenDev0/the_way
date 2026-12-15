from typing import Literal

from pydantic import BaseModel, Field


class SearchConversationHistory(BaseModel):
    """Search the user's previous conversations with you.

    Call this whenever the user refers to something discussed in another conversation
    that you cannot see -- "the report we did", "like we agreed", "the client from last
    week" -- or asks what was decided before. Prefer it over guessing: the earlier
    conversations are saved, not lost."""

    query: str = Field(
        description="Distinctive words from what you are looking for, for example "
        "'progreso landing page price' rather than 'the thing we discussed'"
    )
    limit: int = Field(default=10, ge=1, le=50, description="Maximum number of messages to return")


class OpenVideoForm(BaseModel):
    """Open the app's video form for the user, with the answers they already gave filled in.

    Call this as soon as the user asks for a video (or an animation, a reel, a social post
    as a video) in their own words, instead of asking questions one by one. Fill only what
    they said, exactly as they said it; leave out what they did not say -- never invent a
    value, a text, a colour or a duration. After the call say one short line (the form is
    open, they can adjust it and press the button) and stop: the form sends you the finished
    brief. Do not call it when the message already begins "Tipo de video:" (it came from the form)."""

    kind: Literal["animated", "generated"] | None = Field(
        default=None,
        description="animated: graphics, text, social posts drawn with code; generated: realistic footage with people, places or products",
    )
    what: str | None = Field(default=None, description="What the video must show, in the user's words")
    seconds: int | None = Field(default=None, ge=3, le=30, description="Length in seconds, only if they said it")
    shape: Literal["16:9", "9:16", "1:1"] | None = Field(default=None, description="Only if they said it or named where it is for (reels, stories and TikTok are 9:16)")
    social: bool | None = Field(default=None, description="true when it is a social post in the user's own brand (animated only)")
    texts: list[str] | None = Field(default=None, description="Exact words to show on screen, one per item, as they gave them")
    brand: str | None = Field(default=None, description="The brand's name as they wrote it")
    voice: str | None = Field(default=None, description="Exact words of a voiceover, only if they gave them")
    music: str | None = Field(default=None, description="The music they want, in words")
    subtitles: bool | None = Field(default=None, description="true only if they asked for subtitles or captions on the video")
    also_in: list[Literal["16:9", "9:16", "1:1"]] | None = Field(
        default=None, description="Other shapes they also want the same video in (for the feed and for YouTube), only if they said so"
    )
