from typing import Any, Literal

from pydantic import BaseModel, Field

from src.media.tool_schemas import Position

PROJECT = (
    "Project to save the video in, exactly as ListProjects shows it. Source files are read "
    "from it too, unless written project:<name>/<path> for another of the user's projects"
)
PROMPT = (
    "Everything the clip must show, in detail: subject, action, camera movement, shot "
    "changes, lighting, style, mood, and any sound or dialogue wanted. NEVER ask for readable "
    "text, signs, captions, logos or labels in the picture: a video model cannot spell and draws "
    "gibberish. Describe blank surfaces instead (a plain panel, an empty wall, a blank screen) "
    "and end the prompt with 'no text, no letters, no logos'; the words are added afterwards "
    "with AddTextToVideo. SPEECH: the model makes any person talk and invents what they say "
    "(gibberish, or another language). Unless the task gives exact lines, end the prompt with "
    "'no speech, no dialogue, no voices, only ambient sound'. Given lines go in quotes with "
    "their language: The woman says in Spanish: \"...\" -- and nothing else is spoken."
)
OUTPUT_PATH = "Where to save it inside the project, ending in .mp4 -- for example 'campana/teaser.mp4'."
STORYBOARD_PATH = (
    "The storyboard this video follows: the path CreateStoryboard saved and the user approved, inside "
    "the same project (e.g. 'storyboard.json' in your task folder). Without an approved one the call is "
    "refused before anything is made."
)
SECONDS = (
    "Length in seconds. Seedance 2.0 and Kling 3.0 make 3-15, Seedance 2.5 and Kling 4.0 up "
    "to 30; longer costs more. Leave it out for the model's default."
)
MODEL = (
    "{options} The user picks the final model when they approve, so this is your suggestion."
)
SEEDANCE = "seedance-2.5 or seedance-2.0 (realism, several scenes in one clip)"
KLING_3 = "kling-3 (the cheapest, good for any shot without a talking person)"
KLING_4 = "kling-4 (the best quality for the price, the default)"
KLING_OMNI = "kling-omni (Kling O3: restyle or change a clip while keeping its motion)"

AspectRatio = Literal["16:9", "9:16", "1:1", "21:9", "4:3", "3:4"]


class GenerateVideo(BaseModel):
    """Generate a video clip from text on fal and save it in a project as an .mp4.

    It spends the user's money -- far more than an image -- so the user approves every
    call, even inside a background task, which waits for them, and picks the model as they
    do. One call makes one clip and can take several minutes. Write the full prompt first and
    never call it speculatively.

    Never present a generated clip as footage of a specific real person, venue or event."""

    project: str = Field(description=PROJECT)
    prompt: str = Field(description=PROMPT)
    output_path: str = Field(description=OUTPUT_PATH)
    storyboard_path: str = Field(description=STORYBOARD_PATH)
    shots: list[int] = Field(
        min_length=1, max_length=12,
        description="Which shots of the storyboard this clip makes, by number from 1, e.g. [1] or [2, 3].",
    )
    seconds: int | None = Field(default=None, ge=3, le=30, description=SECONDS)
    aspect_ratio: AspectRatio = Field(
        default="16:9",
        description="16:9 landscape, 9:16 vertical (reels, stories, TikTok), 1:1 square. "
        "Kling 3.0 makes only those three.",
    )
    model: Literal["kling-4", "kling-3", "seedance-2.5", "seedance-2.0"] = Field(
        default="kling-4", description=MODEL.format(options=f"{KLING_4}, {KLING_3}, {SEEDANCE}.")
    )


class AnimateImage(BaseModel):
    """Make a video clip that starts from an image in a project -- a product shot, a
    photo, a generated image -- moving as the prompt says, and save it as an .mp4.

    Approval works as for GenerateVideo: every call asks, and the user picks the model.
    The image sets the framing, so it must already be the shape the clip needs: make it at
    that shape (GenerateImages size 1024x1536 for vertical, 1536x1024 for horizontal) or crop
    it with TransformImage crop_aspect. NEVER rotate an image to change its shape -- the
    picture is then on its side, and so is the whole clip."""

    project: str = Field(description=PROJECT)
    image_path: str = Field(
        description="The image to start from, in that project or as project:<name>/<path>."
    )
    prompt: str = Field(description=PROMPT)
    output_path: str = Field(description=OUTPUT_PATH)
    storyboard_path: str = Field(description=STORYBOARD_PATH)
    shots: list[int] = Field(
        min_length=1, max_length=12,
        description="Which shots of the storyboard this clip makes, by number from 1, e.g. [1] or [2, 3].",
    )
    end_image_path: str | None = Field(
        default=None,
        description="Optional image the clip should end on, for a transition between two frames.",
    )
    aspect_ratio: AspectRatio | None = Field(
        default=None,
        description="The shape the clip must have (9:16 for reels, stories and vertical posts). Give it "
        "whenever the task names a shape: an image of another shape is refused before anything is paid for.",
    )
    seconds: int | None = Field(default=None, ge=3, le=30, description=SECONDS)
    model: Literal["kling-4", "kling-3", "seedance-2.5", "seedance-2.0"] = Field(
        default="kling-4", description=MODEL.format(options=f"{KLING_4}, {KLING_3}, {SEEDANCE}.")
    )


class EditVideo(BaseModel):
    """Make a new video from an existing clip in a project -- restyle it, change the
    setting, swap or add an object or character, change the weather -- keeping its motion,
    and save it as an .mp4. The source must be 3 to 15 seconds for kling-omni, up to 30
    for kling-4.

    Approval works as for GenerateVideo: every call asks, and the user picks the model."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(
        description="The clip to edit (.mp4 or .mov), in that project or as project:<name>/<path>."
    )
    prompt: str = Field(
        description="What to change and what to keep exactly. Refer to the source clip as "
        "@Video1 and to reference images as @Image1, @Image2 and so on."
    )
    output_path: str = Field(description=OUTPUT_PATH)
    reference_image_paths: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="Optional images of a character, product or style to bring into the clip.",
    )
    model: Literal["kling-4", "kling-omni"] = Field(
        default="kling-4", description=MODEL.format(options=f"{KLING_4} or {KLING_OMNI}.")
    )


class LipSyncVideo(BaseModel):
    """Make the person in a clip say its voice track with matching lips, and save a new .mp4.
    This is how a person speaks the EXACT words on screen: a video model told to speak invents
    and mispronounces words, brand names above all. Three steps:
    1. make the clip with the person facing the camera, face clearly visible and fairly large,
       not speaking ('no speech, no dialogue, no voices, only ambient sound'), little head turning;
    2. lay the exact words on it with AddVoiceoverToVideo;
    3. call this on the clip that step 2 saved. The clip's sound is kept exactly as it is.
    Every call asks the user, who picks the model; it costs about as much per second as the
    price shown. Check the frames it returns: the mouth must move and the face must look natural."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(
        description="The clip with the voice already on it (from AddVoiceoverToVideo), in that project or "
        "as project:<name>/<path>."
    )
    output_path: str = Field(description=OUTPUT_PATH)
    model: Literal["veed-lipsync-2", "sync-3", "kling-lipsync"] = Field(
        default="veed-lipsync-2",
        description=MODEL.format(
            options="veed-lipsync-2 ($0.07/s), sync-3 (highest quality, $8/min), or kling-lipsync "
            "(cheapest; only clips of 2-10 s with sides of 720-1920 px)."
        ),
    )


class TextCard(BaseModel):
    """One piece of text on the clip: the words, when they show, and where."""

    text: str = Field(min_length=1, max_length=400, description="The exact words, accents included; line breaks are kept")
    start_seconds: float = Field(default=0, ge=0, description="Seconds into the clip when it appears; 0 is the first frame")
    end_seconds: float | None = Field(
        default=None, gt=0, description="Seconds into the clip when it disappears. Leave it out to keep it to the end."
    )
    position: Position | None = Field(default=None, description="Where this text goes; left out, it takes the clip-wide position.")


class AddTextToVideo(BaseModel):
    """Put exact text on a video clip in a project -- a title, a caption, a price, a call to
    action, a name -- and save a new .mp4. This is the ONLY way to get readable text in a
    video: a model that generates video cannot spell, so make the clip with no text in it
    and add every word here. The words come out exactly as written, in a clean font, with
    accents. One call can put several pieces of text on one clip at different seconds (a
    title, then a caption, then a closing line); do it in one call, because each call
    re-encodes the clip. It costs nothing and the sound is kept as it is.
    Not for a video made with the brand theme (a motion plan): it draws its own words, and these
    would be drawn over them -- change the plan's text and render again instead.

    For text on a still picture use AddTextToImage."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    texts: list[TextCard] = Field(min_length=1, max_length=12, description="What to show, each with its own seconds and position")
    position: Position = Field(default="bottom", description="Where every text goes unless it names its own position.")
    output_path: str | None = Field(
        default=None,
        description="Where to save it, ending in .mp4. Defaults to the clip's name with '-con-texto' added, beside it.",
    )
    size: int | None = Field(default=None, ge=6, le=1000, description="Letter height in pixels; about 1/18 of the width by default.")
    color: str = Field(default="white", description="Text colour: a name or a hex like '#ffcc00'")
    font: Literal["sans", "sans-bold", "serif"] = Field(default="sans-bold")
    box: str | None = Field(
        default=None,
        description="A colour for a box behind the text, e.g. 'black', so it reads over any footage. Recommended for captions.",
    )
    box_opacity: float = Field(default=0.6, ge=0, le=1)
    margin: int | None = Field(default=None, ge=0, description="Distance from the edge in pixels.")
    max_width: float = Field(default=0.9, ge=0.2, le=1, description="Widest the text may run, as a share of the video's width.")
    fade_seconds: float = Field(default=0.25, ge=0, le=2, description="Fade in and out of each text; 0 for a hard cut.")
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


class AddLogoToVideo(BaseModel):
    """Lay a brand's real logo file over a video clip in a project and save a new .mp4: in a
    corner for the whole clip, or across the middle for the last seconds as a closing card. This
    is the ONLY way to get a logo into a video. A video or image model cannot draw one -- it
    makes an imitation with garbled letters -- so never ask for a logo in a prompt and never
    generate a picture of one; use the logo file from the brand's library folder (a PNG with
    transparency works best). The sound is kept as it is and it costs nothing."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    logo_path: str = Field(description="The logo image, in that project or as project:<name>/<path>.")
    output_path: str | None = Field(
        default=None,
        description="Where to save it, ending in .mp4, as a plain path. Defaults to the clip's name with '-con-logo' added, beside it.",
    )
    position: Position = Field(default="bottom-right")
    scale: float = Field(default=0.22, gt=0, le=1, description="The logo's width as a share of the video's: 0.22 is about a fifth.")
    opacity: float = Field(default=1.0, ge=0, le=1)
    margin: int | None = Field(default=None, ge=0, description="Distance from the edge in pixels.")
    start_seconds: float = Field(default=0, ge=0, description="Seconds into the clip when it appears; 0 is the first frame.")
    end_seconds: float | None = Field(default=None, gt=0, description="When it disappears. Leave it out to keep it to the end.")
    fade_seconds: float = Field(default=0.25, ge=0, le=2, description="Fade in and out; 0 for a hard cut.")
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


class RemoveVideoAudio(BaseModel):
    """Take the sound off a video clip in a project and save a new silent .mp4. Video models
    invent speech whenever a person is on screen -- gibberish, or in another language -- so use
    this on a clip that must have no voices, or whose own sound is not wanted. The picture is
    not touched and it costs nothing. To put exact words over a clip instead, use
    AddVoiceoverToVideo."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    output_path: str | None = Field(
        default=None,
        description="Where to save it, ending in .mp4. Defaults to the clip's name with '-sin-audio' added, beside it.",
    )
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


Voice = Literal["cedar", "marin", "alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"]


class VoiceLine(BaseModel):
    """One thing said over the clip: the exact words and the second it starts."""

    text: str = Field(
        min_length=1, max_length=600,
        description="The exact words, in the language they are spoken in, spelled and accented as they must sound",
    )
    start_seconds: float = Field(
        default=0, ge=0,
        description="The earliest second the line may start; 0 is the first frame. Lines are said one after another and never over each other: a line that would start while the one before is still talking waits for it, so this is only a wish for where it begins",
    )


class CaptionLine(BaseModel):
    """One line of speech to write on the clip, with the seconds it is said."""

    text: str = Field(min_length=1, max_length=600, description="The exact words said, spelled and accented as they must read")
    start_seconds: float = Field(ge=0, description="When the line starts being said")
    end_seconds: float = Field(gt=0, description="When it stops")


class AddSubtitlesToVideo(BaseModel):
    """Write the words of a voice on a clip as subtitles, a few words at a time at the bottom, each
    group on screen while it is said, and save a new .mp4. Most social video is watched with the
    sound off, so a video with a voice (or someone speaking) should have them. For a voice you add
    with AddVoiceoverToVideo just pass captions=true there: the words are timed to the real speech.
    Use this one for a clip that already has speech or a voice (lines from TranscribeMedia, or the
    start and end each line was given). In a vertical video the words sit above where the apps put
    their buttons. Not for a video made with the brand theme (a motion plan): its own captions=true
    already writes the words. It costs nothing and the sound is kept as it is."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    lines: list[CaptionLine] = Field(min_length=1, max_length=60, description="What is said and when, in order")
    output_path: str | None = Field(
        default=None,
        description="Where to save it, ending in .mp4, as a plain path. Defaults to the clip's name with '-con-subtitulos' added, beside it.",
    )
    color: str = Field(default="white", description="The words' colour: a name or hex. A brand's text colour on its own ground works.")
    box: str | None = Field(default="black", description="The colour of the band behind the words so they read on any picture; null for none.")
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


ReframeShape = Literal["16:9", "9:16", "1:1", "4:5"]


class ReframeVideo(BaseModel):
    """Make a finished video in other shapes, to post it in more places: 9:16 for reels, stories and
    TikTok, 1:1 and 4:5 for the feed, 16:9 for YouTube, Facebook and LinkedIn. Do it LAST, after the
    voice, the music, the subtitles and the logo, so every version has them. 'fit' (the default) keeps the
    whole picture, centred over a blurred copy of itself, so no word or face is cut off; 'crop'
    fills the new shape and cuts the sides: only for footage with nothing important at its edges
    and no text. A video drawn with code is better remade in each shape with RenderCodeVideo and
    the same plan. Each shape is saved as its own file, named after the clip and the shape.
    It costs nothing and the sound is kept as it is."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The finished clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    shapes: list[ReframeShape] = Field(
        min_length=1, max_length=3, description="The shapes to make, other than the one the clip already has"
    )
    mode: Literal["fit", "crop"] = Field(default="fit", description="fit keeps everything; crop fills the shape")
    overwrite: bool = Field(default=False, description="Replace files already there. Only when the user asked for that.")


class AddVoiceoverToVideo(BaseModel):
    """Put an exact spoken voice over a video clip in a project and save a new .mp4. This is the
    ONLY way to get exact words, in the right language, spoken in a video: a model that generates
    video makes people say made-up things. Make the clip with nobody speaking and add the words
    here. The clip's own sound is replaced by the voice, unless keep_original_sound keeps it
    quietly underneath (music, ambience).

    The user approves every call and sees the words first, so write the lines in full, in the
    client's language. A sentence is ONE line: never cut a sentence into lines, or the voice
    stops and restarts with a gap in the middle. Use several lines only for separate sentences
    that really are seconds apart. Fit the whole script to the clip: at a natural pace about 2 words a
    second, so a 6 s clip holds about 10 words and an 8 s clip about 14, pauses included. The lines are
    said one after another and never over each other (a line that would start too early is moved
    later, and the reply says so), so you do not have to time them exactly -- only the total has to
    fit. If the whole script is longer than the clip it is refused once, with how many words to cut in
    total; shorten the lines and call again -- never remake, extend or re-edit the clip to fit the voice,
    and never speed the voice up. Every change you make to the text or the audio after a refusal goes
    in adjustment_reason, which the user reads before approving.
    The voice is levelled to a normal loudness. It costs a few cents; the picture is not touched.
    For on-screen talking with moving lips use GenerateVideo with the lines in its prompt instead."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    lines: list[VoiceLine] = Field(
        min_length=1, max_length=12, description="What is said, each line with the second it starts"
    )
    output_path: str | None = Field(
        default=None,
        description="Where to save it in this project, ending in .mp4, as a plain path like 'gre-final.mp4' "
        "(no project: prefix, no < > : \" \\ | ? *). Defaults to the clip's name with '-con-voz' added, beside it.",
    )
    voice: Voice = Field(default="cedar", description="The voice: cedar and onyx deep, marin and coral warm, nova bright.")
    delivery: str | None = Field(
        default=None,
        max_length=300,
        description="How to say it, in plain words: tone, accent, pace -- e.g. 'warm and calm, neutral Latin American Spanish'. "
        "Left out, it is calm and unhurried with short pauses.",
    )
    speed: float = Field(default=1.0, ge=0.7, le=1.3, description="Speaking speed; 1.0 is natural. Stay at or below 1.1: faster sounds rushed.")
    keep_original_sound: bool = Field(
        default=False,
        description="Keep the clip's own sound quietly under the voice. Leave false when the clip has people who might speak, so their invented speech is gone.",
    )
    original_volume: float = Field(default=0.25, ge=0.05, le=1, description="Volume of the kept sound, 1 being as it was.")
    captions: bool = Field(
        default=False,
        description="Also write the words on the video as subtitles, timed to when each is really said. "
        "Set it for a post or reel: most people watch with the sound off. Not for a brand-theme motion plan "
        "(its own captions=true writes them).",
    )
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")
    adjustment_reason: str | None = Field(
        default=None,
        max_length=500,
        description="Only when retrying after this tool refused the lines: what you changed from the lines, voice or speed "
        "given in the task and why it was necessary, in the user's language -- e.g. 'Line 4 took 2.0s and ran 0.9s past "
        "the 9s clip, so I cut it from 7 words to 4: ...'. Shown to the user above the words for approval.",
    )


class VideoScene(BaseModel):
    source_path: str = Field(
        description="A picture (.png, .jpg, .webp) or a clip (.mp4, .mov) in the project, or as "
        "project:<name>/<path>."
    )
    seconds: float | None = Field(
        default=None,
        gt=0,
        le=30,
        description="How long it is on screen. A picture defaults to 3 seconds; a clip to all of it "
        "(a shorter number keeps only its start).",
    )


class ComposeVideo(BaseModel):
    """Join several pictures and clips of a project into ONE video, in the order given, and save
    it as an .mp4. This is how a video is made from the user's own images ("use these three
    images in the video"): AnimateImage takes one start picture and one end picture and
    GenerateVideo takes none, so only this puts every picture in. Each scene is cropped (or padded)
    to the video's shape; pictures can drift slowly (zoom), and scenes can cut or cross-fade. The
    result has no sound -- add a voice with AddVoiceoverToVideo, words with AddTextToVideo and a
    logo with AddLogoToVideo afterwards. It costs nothing and asks nothing.

    EVERY scene the user asked for must be in the list: a picture left out is a picture they
    asked for and did not get."""

    project: str = Field(description=PROJECT)
    scenes: list[VideoScene] = Field(min_length=1, max_length=12, description="In the order they appear.")
    output_path: str = Field(description=OUTPUT_PATH)
    aspect_ratio: Literal["16:9", "9:16", "1:1", "4:3", "3:4"] = Field(
        default="16:9", description="The video's shape: 9:16 for reels, stories and TikTok."
    )
    fit: Literal["cover", "contain"] = Field(
        default="cover",
        description="cover fills the frame and crops the edges of a picture of another shape; contain "
        "shows all of it with black bars.",
    )
    motion: Literal["none", "zoom"] = Field(
        default="none", description="zoom: each picture pushes in slowly, so it is not a still. Clips are left as they are."
    )
    transition: Literal["cut", "fade"] = Field(default="cut", description="How one scene gives way to the next.")
    transition_seconds: float = Field(default=0.5, ge=0.1, le=2, description="The length of a fade.")
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


SCENE_PLAN = (
    "A scene plan -- the way to make a video in a theme with places and people: { set, actors, props, "
    "actions, shots } as ReadVideoTheme describes. The theme builds it from tested pieces (rooms, furniture, "
    "people who sit, talk, gesture, walk and pick things up) and a director frames every shot (wide, "
    "close-up, over the shoulder, reaction, insert, follow...) in this video's shape. Its shots are the "
    "storyboard's shots, one for one. Give a plan or html, not both; a plan needs a theme. With theme brand the plan is "
    "a MOTION PLAN -- { brand, scenes } -- for a social post about who the user is and what they offer; see "
    "ReadVideoTheme(brand)."
)

SCENE_CONTRACT = (
    "A complete HTML page that draws the video with Three.js, one frame at a time. The page must "
    "define window.renderFrame(seconds), which draws the picture for that moment and returns (it may "
    "be async); the server calls it for every frame from 0 up to the length, so the page never runs "
    "its own clock: no requestAnimationFrame loop, no Date.now, performance.now, setTimeout or "
    "unseeded Math.random -- everything is a function of `seconds`. Load Three.js with "
    "`<script type=\"module\">import * as THREE from 'three';</script>` (r170; no other import "
    "works). Create the WebGLRenderer with {antialias: true, preserveDrawingBuffer: true}, size it "
    "to innerWidth x innerHeight and append its canvas to a body with margin 0 and overflow hidden. "
    "There is NO network and no files: no fonts, images or models from a URL (small images may be "
    "data: URIs). Text is drawn INTO the 3D scene as a canvas texture on a surface -- with a theme, "
    "signText() on a sign, a shop window or a screen, so it is lit, seen in perspective and hidden "
    "behind what stands in front of it, like everything else in the world. Never lay text over the "
    "canvas as an HTML element, and never leave a word floating in the air unless the storyboard asks "
    "for a title card. Anything that loads asynchronously goes in a promise assigned to window.sceneReady."
)


class RenderCodeVideo(BaseModel):
    """Make a video from code: a Three.js scene is played frame by frame in a real browser and
    saved as an .mp4. For graphics, 3D, motion design, explainers, title and end cards, charts
    and product mock-ups -- anything drawn, never filmed. For footage of people and real places
    use GenerateVideo instead.

    It follows the storyboard the user approved (CreateStoryboard), shot by shot: same length,
    shape and theme, the same things seen in each shot, the same words in the same places. The
    user approves every call, and the video has no sound: add a voice with AddVoiceoverToVideo
    and music with AddMusicToVideo. Text inside the scene is exact, unlike a generated clip. The
    reply carries one frame per second, each labelled with its shot: check every one against the
    storyboard before you use it. If the scene throws, the reply carries the error."""

    project: str = Field(description=PROJECT)
    output_path: str = Field(description=OUTPUT_PATH)
    storyboard_path: str = Field(description=STORYBOARD_PATH)
    summary: str = Field(
        max_length=800,
        description="What the video shows, shot by shot as in the storyboard, in the user's language -- and, "
        "when retrying, what changed from the last attempt and why. The user reads this to approve the call; "
        "do not put code in it.",
    )
    plan: dict[str, Any] | None = Field(default=None, description=SCENE_PLAN)
    html: str | None = Field(default=None, description="Instead of a plan, for what no plan can show: " + SCENE_CONTRACT)
    seconds: float = Field(gt=0, le=30, description="Length of the video; at most 30.")
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = Field(
        default="16:9", description="9:16 for reels, stories and TikTok."
    )
    resolution: Literal["720p", "1080p"] = Field(
        default="720p", description="1080p takes about twice as long to make; 720p unless the task asks."
    )
    fps: int = Field(default=30, ge=12, le=30, description="Frames per second.")
    theme: Literal["blocks", "anime", "neon", "brand"] | None = Field(
        default=None,
        description="The visual theme when the task names one (or brand, for a post made in the user's own brand): then call ReadVideoTheme first, and the page can "
        "`import { ... } from 'theme'` for that theme's helpers. Leave out for a free style; the page then "
        "has no 'theme' import.",
    )
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


class Shot(BaseModel):
    """One shot of the storyboard: what is seen from one second to another."""

    start_seconds: float = Field(ge=0, description="When the shot starts; the first starts at 0.")
    end_seconds: float = Field(gt=0, description="When it ends: the next shot starts exactly here.")
    shows: str = Field(
        min_length=1, max_length=600,
        description="What is on screen, concretely, in the user's language: the place, who is there, what they do "
        "and what changes during the shot -- e.g. 'A woman walks down a street of shops, looking at the shop "
        "windows as she passes them.'",
    )
    camera: str = Field(
        min_length=1, max_length=200,
        description="The camera, in plain words: 'follows her from behind at shoulder height', 'slow push in on "
        "the shop front', 'goes through the door after her'.",
    )
    on_screen_text: list[str] = Field(
        default_factory=list, max_length=6,
        description="Every word seen in this shot, exactly as spelled, each with WHERE it is: 'On the sign "
        "above the shop door: Soullens Studios'. Words belong on things in the scene (signs, windows, screens); "
        "a floating title only when the task asks for one. Empty when nothing is written.",
    )
    sound: str | None = Field(
        default=None, max_length=300,
        description="What is heard in this shot when it matters: a voice line, a music change, a sound.",
    )
    pieces: list[str] = Field(
        default_factory=list, max_length=12,
        description="For a code video: the ready-made pieces of the theme this shot is built from, by name "
        "(person, street, shopFront, door, followCamera...) as ReadVideoTheme lists them.",
    )


class ShotPicture(BaseModel):
    start_seconds: float = Field(ge=0, description="When the shot starts, in seconds from the video's start.")
    end_seconds: float = Field(gt=0, description="When it ends; the next shot starts here.")
    prompt: str = Field(
        default="", max_length=800,
        description="Generated videos only: the picture of this shot in words -- the place, who is in it and "
        "what they do, the framing (wide, close-up, over the shoulder), the light, the look. Code videos leave it "
        "empty: their picture is drawn from the scene itself.",
    )


class DrawStoryboard(BaseModel):
    """Draw the storyboard's pictures: one per shot, captioned 'TOMA n · a-b s', on one sheet
    saved as a .jpg. You see the sheet in the reply; the user sees it when they approve the
    storyboard (CreateStoryboard's pictures_path). Always do this right before CreateStoryboard.

    - code videos: give the scene plan (or page) you will render, exactly as RenderCodeVideo will
      take it; each picture is the scene at the middle of its shot, exactly as the video will show
      it. Free. A plan is critiqued first: shots that cover the video, cut often enough, different
      from each other, everyone on screen and doing something.
    - generated videos: give each shot's prompt; a quick image model sketches it (about US$0.003 a
      picture), so the user judges the framing and look before any paid clip.

    Look at every picture against its shot: is it what the shot says, from that camera, with the
    words where they belong? Fix the scene or the prompt and draw again until it is."""

    project: str = Field(description=PROJECT)
    path: str = Field(
        default="storyboard.jpg",
        description="Where to save the sheet inside the project, ending in .jpg -- in your task folder, named after the "
        "video so it never replaces another video's storyboard: 'printer-neon-storyboard.jpg', not 'storyboard.jpg'.",
    )
    kind: Literal["code", "generated"] = Field(description="The same kind the storyboard will have.")
    aspect_ratio: Literal["16:9", "9:16", "1:1", "21:9", "4:3", "3:4"] = Field(description="The video's shape.")
    shots: list[ShotPicture] = Field(min_length=1, max_length=12, description="The storyboard's shots, in order.")
    plan: dict[str, Any] | None = Field(
        default=None, description="Code videos: the scene plan you will render, as RenderCodeVideo takes it."
    )
    html: str | None = Field(
        default=None,
        description="Code videos without a plan: the complete scene page, as RenderCodeVideo takes it.",
    )
    theme: Literal["blocks", "anime", "neon", "brand"] | None = Field(default=None, description="Code videos: the scene's theme.")


class CreateStoryboard(BaseModel):
    """Plan a video shot by shot and have the user approve the plan BEFORE any video is made --
    code-drawn (RenderCodeVideo) or generated (GenerateVideo, AnimateImage). Those tools refuse to
    run without an approved storyboard that matches them, so this is always the first video step.

    Draw its pictures with DrawStoryboard first and pass that sheet as pictures_path.

    The user reads it as a storyboard: every shot's picture with its seconds, what is seen, the camera, the
    exact words on screen and where they are, the brand name as shown, the music and the voice.
    Changes they ask for come back to you: apply every one and call again with adjustment_reason.
    Once approved it is saved at `path`; make the video to match it exactly, shot by shot."""

    project: str = Field(description=PROJECT)
    path: str = Field(
        default="storyboard.json",
        description="Where to save it inside the project, ending in .json -- in your task folder, named after the video "
        "so it never replaces another video's storyboard where it is delivered: 'printer-neon-storyboard.json', not "
        "'storyboard.json'.",
    )
    pictures_path: str = Field(
        description="The sheet of pictures DrawStoryboard saved for these shots, in the same project. The user "
        "approves the storyboard looking at it."
    )
    title: str = Field(min_length=1, max_length=120, description="A short name for the video.")
    kind: Literal["code", "generated"] = Field(
        description="code: drawn with code by RenderCodeVideo (animated, 3D, motion graphics, a theme). "
        "generated: clips from a video model (GenerateVideo, AnimateImage)."
    )
    seconds: float = Field(gt=0, le=120, description="The whole video's length: the last shot ends here.")
    aspect_ratio: Literal["16:9", "9:16", "1:1", "21:9", "4:3", "3:4"] = Field(description="The video's shape.")
    theme: Literal["blocks", "anime", "neon", "brand"] | None = Field(
        default=None, description="For a code video in a theme: the theme it is drawn in."
    )
    brand_name: str | None = Field(
        default=None, max_length=120,
        description="The brand's name EXACTLY as it must be read on screen (its full name from the brand pack, e.g. "
        "'Soullens Studios', never a folder name or an abbreviation unless the user wrote it so).",
    )
    look: str = Field(
        min_length=1, max_length=600,
        description="The look in words: style, palette (the brand's hex colours when there is a brand), light, mood.",
    )
    music: str | None = Field(
        default=None, max_length=300,
        description="The background music in words (genre, mood, tempo -- e.g. 'upbeat lo-fi, light drums, 100 bpm'), "
        "or leave it out for none. Laid on afterwards with AddMusicToVideo.",
    )
    voiceover: list[str] = Field(
        default_factory=list, max_length=12,
        description="The exact lines of a voiceover, in order, when there is one. Empty for none.",
    )
    shots: list[Shot] = Field(
        min_length=1, max_length=12,
        description="The shots in order, back to back: the first starts at 0, each starts where the one before "
        "ends, and the last ends at `seconds`.",
    )
    adjustment_reason: str | None = Field(
        default=None, max_length=600,
        description="Only when calling again after the user asked for changes: what you changed, in their language. "
        "Shown to them above the storyboard.",
    )


class AddMusicToVideo(BaseModel):
    """Lay background music under a video clip in a project and save a new .mp4. The music is
    either a file the user has (music_path: an .mp3, .wav or .m4a in a project or the brand's
    library) or made to measure from a description (prompt) by a music model on fal -- an
    instrumental of the clip's length, about US$0.03. If the clip already has a voice the music
    is kept under it and dips while anyone speaks; otherwise it plays at a normal level. It fades
    in and out with the clip. Do this LAST, after any voiceover. The picture is not touched.
    The user approves every call."""

    project: str = Field(description=PROJECT)
    video_path: str = Field(description="The clip (.mp4 or .mov), in that project or as project:<name>/<path>.")
    prompt: str | None = Field(
        default=None, max_length=500,
        description="The music to make, in English: genre, instruments, mood, tempo -- e.g. 'cheerful acoustic "
        "pop instrumental, ukulele and claps, 110 bpm'. No artist or song names. Leave out when music_path is given.",
    )
    music_path: str | None = Field(
        default=None,
        description="A music file to use instead of making one, in that project or as project:<name>/<path>.",
    )
    output_path: str | None = Field(
        default=None,
        description="Where to save it in this project, ending in .mp4, as a plain path. Defaults to the clip's name "
        "with '-con-musica' added, beside it.",
    )
    volume: float = Field(
        default=0.35, ge=0.05, le=1,
        description="The music's level under a voice (1 is as loud as the voice); ignored when the clip has no voice.",
    )
    overwrite: bool = Field(default=False, description="Replace a file already at output_path. Only when the user asked for that.")


class ReadVideoTheme(BaseModel):
    """Read how to build a video in one of the visual themes (Bloques, Anime, Neón retro, or Redes sociales: the user's own brand as the look): its
    rules, its helper functions and a complete example scene that renders correctly. Read it
    BEFORE you write the scene for a task that names a theme, then call RenderCodeVideo with the
    same theme. It costs nothing and asks nothing."""

    theme: Literal["blocks", "anime", "neon", "brand"] = Field(
        description="blocks: plastic toy bricks. anime: cel-shaded, outlines, speed lines, impact text. "
        "neon: synthwave night, glowing grid and wireframes. brand: the user's own brand (colours, name, logo) as the look, "
        "for social posts -- an announcement, an offer, a product, a tip, a testimonial, a list, a before and after."
    )
