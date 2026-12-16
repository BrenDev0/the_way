# OpenAI's GPT Image 2.5 pair. Flare is the fast default -- GPT Image 2 quality at about
# half the latency. Sunburst is the most capable, with more detail and style, and keeps
# details best across repeated edits. Whoever approves the call picks between them.
FLARE = "gpt-image-2.5-flare"
SUNBURST = "gpt-image-2.5-sunburst"
OPENAI_MODELS = (FLARE, SUNBURST)

# Google's Nano Banana family, on fal with the organization's fal key -- the endpoints the
# canvas uses (src/canvases/models.py). Pro follows references and renders text best;
# Nano Banana is the quick one; 2.1 makes images from text only (no edit endpoint on fal).
NANO_BANANA_PRO = "nano-banana-pro"
NANO_BANANA = "nano-banana"
NANO_BANANA_21 = "nano-banana-2.1"
FAL_MODELS = (NANO_BANANA_PRO, NANO_BANANA, NANO_BANANA_21)
# an edit asked of a model that cannot edit is made with this one
FAL_EDIT_FALLBACK = NANO_BANANA_PRO

MODELS = (*OPENAI_MODELS, *FAL_MODELS)
DEFAULT_MODEL = FLARE

SIZES = ("auto", "1024x1024", "1536x1024", "1024x1536")
QUALITIES = ("auto", "low", "medium", "high", "xhigh", "max")
BACKGROUNDS = ("auto", "opaque", "transparent")
FORMATS = ("png", "jpeg", "webp")

# One approval covers a run's images -- the first call asks, and the rest of that run (a
# chat reply, a background task) goes on without asking, up to this many images in all,
# generated and edited together, with the model the user picked. Past it, it asks again.
IMAGES_PER_APPROVAL = 10

MAX_IMAGES_PER_CALL = 8

# The calls that allowance covers; anything else that must ask (a video) asks every time.
TOOLS = frozenset({"GenerateImages", "EditImage"})


def images_in(name: str, args: dict) -> int:
    """How many images a call makes -- what it costs against the run's allowance."""
    if name == "GenerateImages":
        return max(1, len(args.get("images") or []))
    if name == "EditImage":
        return max(1, len(args.get("output_paths") or []))
    return 0
# What the edit endpoint accepts as references.
MAX_REFERENCE_IMAGES = 4
MAX_REFERENCE_BYTES = 50 * 1024 * 1024

# A single image at max quality can take a while.
REQUEST_TIMEOUT_SECONDS = 300

# fal takes an aspect ratio, not pixels; and a resolution where OpenAI takes a quality
FAL_ASPECTS = {"1024x1024": "1:1", "1536x1024": "3:2", "1024x1536": "2:3"}
FAL_RESOLUTIONS = {"high": "2K", "xhigh": "2K", "max": "4K"}  # anything else: 1K
