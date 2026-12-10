from dataclasses import dataclass

# Every model runs on fal (fal.ai), on the organization's fal key. Each one names its fal
# endpoint per mode -- None where it does not do that -- and the inputs that endpoint takes,
# which differ between families: Kling wants start_image_url and Kling 4 an integer duration.


@dataclass(frozen=True)
class VideoModel:
    label: str
    text: str | None  # text to video
    image: str | None  # image to video
    edit: str | None  # video to video edit
    image_field: str = "image_url"
    min_seconds: int = 4
    max_seconds: int = 15
    seconds_as_int: bool = False
    # text to video only: from an image, the image sets the frame
    aspect_ratios: tuple[str, ...] = ()


SEEDANCE_25 = "seedance-2.5"
SEEDANCE_20 = "seedance-2.0"
KLING_3 = "kling-3"
KLING_4 = "kling-4"
KLING_OMNI = "kling-omni"

SEEDANCE_RATIOS = ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16")

MODELS_BY_KEY = {
    SEEDANCE_25: VideoModel(
        label="Seedance 2.5",
        text="bytedance/seedance-2.5/text-to-video",
        image="bytedance/seedance-2.5/image-to-video",
        edit=None,
        max_seconds=30,
        aspect_ratios=SEEDANCE_RATIOS,
    ),
    SEEDANCE_20: VideoModel(
        label="Seedance 2.0",
        text="bytedance/seedance-2.0/text-to-video",
        image="bytedance/seedance-2.0/image-to-video",
        edit=None,
        aspect_ratios=SEEDANCE_RATIOS,
    ),
    KLING_3: VideoModel(
        label="Kling 3.0",
        text="fal-ai/kling-video/v3/pro/text-to-video",
        image="fal-ai/kling-video/v3/pro/image-to-video",
        edit=None,
        image_field="start_image_url",
        min_seconds=3,
        aspect_ratios=("16:9", "9:16", "1:1"),
    ),
    KLING_4: VideoModel(
        label="Kling 4.0",
        text="kling/v4/text-to-video",
        image="kling/v4/image-to-video",
        edit="kling/v4/video-to-video/edit",
        image_field="start_image_url",
        min_seconds=3,
        max_seconds=30,
        seconds_as_int=True,
        aspect_ratios=("16:9", "9:16", "1:1", "21:9"),
    ),
    KLING_OMNI: VideoModel(
        label="Kling Omni (O3)",
        text=None,
        image=None,
        edit="fal-ai/kling-video/o3/standard/video-to-video/edit",
    ),
}

# Whoever approves picks among the models that do what the call asks.


@dataclass(frozen=True)
class LipSyncModel:
    """A fal model that moves a person's lips to a voice track. Each takes the clip and the
    audio as URLs (video_url, audio_url) and answers video.url. The limits are those its page
    states; a clip outside them is refused before anything is paid for."""

    label: str
    endpoint: str
    price: str
    min_seconds: float = 0
    max_seconds: float | None = None
    min_side: int | None = None
    max_side: int | None = None


VEED_LIPSYNC_2 = "veed-lipsync-2"
SYNC_3 = "sync-3"
KLING_LIPSYNC = "kling-lipsync"

LIPSYNC_BY_KEY = {
    VEED_LIPSYNC_2: LipSyncModel(label="VEED Lipsync 2", endpoint="veed/lipsync/v2", price="$0.07 a second"),
    SYNC_3: LipSyncModel(label="Sync 3", endpoint="fal-ai/sync-lipsync/v3", price="$8 a minute"),
    KLING_LIPSYNC: LipSyncModel(
        label="Kling LipSync",
        endpoint="fal-ai/kling-video/lipsync/audio-to-video",
        price="$0.014 a second, billed in 5 s steps",
        min_seconds=2, max_seconds=10, min_side=720, max_side=1920,
    ),
}
LIPSYNC_MODELS = tuple(LIPSYNC_BY_KEY)
DEFAULT_LIPSYNC = VEED_LIPSYNC_2

TEXT_MODELS = tuple(key for key, model in MODELS_BY_KEY.items() if model.text)
IMAGE_MODELS = tuple(key for key, model in MODELS_BY_KEY.items() if model.image)
EDIT_MODELS = tuple(key for key, model in MODELS_BY_KEY.items() if model.edit)
DEFAULT_MODEL = KLING_4

QUEUE_URL = "https://queue.fal.run"
# Sources go to fal's CDN: the key buys a short-lived upload token, and the file is posted
# with it to the base_url the token names.
UPLOAD_TOKEN_URL = "https://rest.fal.ai/storage/auth/token?storage_type=fal-cdn-v3"

# What the endpoints accept as sources: Kling 4 takes images up to 30 MB. Kling Omni takes
# videos up to 200 MB, but past 100 MB fal's CDN wants a multipart upload, which this does
# not do -- a clip of 15-30 seconds is well under it.
MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_VIDEO_BYTES = 100 * 1024 * 1024

# A video is made as a job on fal's side: submitted, then polled until it is done. Measured: a
# 9-second clip takes 9 to 11 minutes, so a 15-second one can pass 15 and a 30-second one more.
# Past this, the job is abandoned, and fal is asked to cancel it (it can only do so while the job
# still waits in its queue).
REQUEST_TIMEOUT_SECONDS = 120
POLL_SECONDS = 5
TIMEOUT_SECONDS = 30 * 60

# Text laid over a finished clip (overlay.py), on the server's own ffmpeg.
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
PROBE_TIMEOUT_SECONDS = 30
TEXT_TIMEOUT_SECONDS = 10 * 60
MAX_TEXT_VIDEO_SIDE = 2560

# Sound on a finished clip (sound.py): the audio track dropped, or a voice put over it.
SOUND_TIMEOUT_SECONDS = 10 * 60
VOICEOVER_MODEL = "gpt-4o-mini-tts"
VOICEOVER_DEFAULT_VOICE = "cedar"
VOICEOVER_REQUEST_TIMEOUT_SECONDS = 120
VOICEOVER_DEFAULT_DELIVERY = "Calm, natural and unhurried, clearly articulated, with a short pause between phrases."
VOICEOVER_LOUDNESS_LUFS = -16
# Dead air past these is reported back to the agent: between two lines, and after the last.
VOICEOVER_MAX_GAP_SECONDS = 1.0
VOICEOVER_MAX_TAIL_SECONDS = 1.5
# A voice at a natural pace says about this many words a second, pauses included: a script longer
# than that does not fit its clip, so the storyboard is refused before anything is made.
VOICEOVER_WORDS_PER_SECOND = 2.2

# A voice may run this far past the last second before it counts as not fitting the clip.
VOICEOVER_SLACK_SECONDS = 0.3
# The pause kept between two lines when one has to wait for the line before it to finish.
VOICEOVER_LINE_GAP_SECONDS = 0.35

# Background music (AddMusicToVideo): made to measure on fal when no file is given -- an
# instrumental of the clip's length, about US$0.03 a track.
# The finished (post-trained) model. Not ".../music/base/...": that is the raw checkpoint fal
# offers for fine-tuning, and it answered a jazz prompt with a track of plain noise.
MUSIC_ENDPOINT = "fal-ai/stable-audio-3/small/music/text-to-audio"
# Music crosses zero a few hundred to a few thousand times a second; hiss and static cross it
# on every other sample or so. Past this share of samples a track is noise, not music.
MUSIC_MAX_ZERO_CROSSINGS = 0.2

# Storyboard sketches for generated videos: one fast picture per shot.
SKETCH_ENDPOINT = "fal-ai/flux/schnell"
SKETCH_POLL_SECONDS = 1
SKETCH_TIMEOUT_SECONDS = 3 * 60
MUSIC_MAX_SECONDS = 120
MUSIC_LOUDNESS_LUFS = -16
MAX_MUSIC_BYTES = 30 * 1024 * 1024
MUSIC_NEGATIVE_PROMPT = "vocals, singing, voice, speech, lyrics"

# ComposeVideo: how long a picture stays on screen when the scene does not say, and how many
# scenes (and bytes of them) one video may join.
COMPOSE_PICTURE_SECONDS = 3.0
COMPOSE_MAX_SCENES = 12
COMPOSE_MAX_TOTAL_BYTES = 300 * 1024 * 1024
