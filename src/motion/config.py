from pathlib import Path

from src.core.settings.motion import settings

SHARED_SECRET = settings.MOTION_SHARED_SECRET
SECRET_HEADER = "X-Motion-Secret"

TIMEOUT_SECONDS = settings.MOTION_TIMEOUT_SECONDS
MAX_CONCURRENT = settings.MOTION_MAX_CONCURRENT

MAX_HTML_BYTES = 2 * 1024 * 1024
MIN_SIDE = 240
MAX_SIDE = 1920
MIN_FPS = 12
MAX_FPS = 30
MAX_SECONDS = 30
MAX_STILLS = 12
SETUP_TIMEOUT_SECONDS = 20
FRAME_TIMEOUT_SECONDS = 10

THREE_URL = "https://motion.invalid/three.module.min.js"
THREE_FILE = Path(__file__).parent / "vendor" / "three.module.min.js"

# WebGL without a GPU goes through SwiftShader.
CHROMIUM_ARGS = [
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
]

FFMPEG = "ffmpeg"
ENCODE_TIMEOUT_SECONDS = 60

THEMES = ("blocks", "anime", "neon", "brand")
THEME_DIR = Path(__file__).parent / "vendor" / "themes"
THEME_BASE = "https://motion.invalid/themes/"
