"""Limits and choices for video canvases.

A canvas is the video team's board: a row per scene, with the reference images, the image
generations made from them and the clip animated from the chosen image. The numbers come
from the team's real projects -- 33 master scenes of 5 to 6 images is about 200 image nodes
and a few hundred connections -- with room to spare.
"""

MAX_TITLE_CHARS = 200
MAX_STYLE_PROMPT_CHARS = 4000
MAX_PROMPT_CHARS = 8000
MAX_TEXT_CHARS = 8000

MAX_NODES_PER_CANVAS = 3000
MAX_EDGES_PER_CANVAS = 6000
# One request, one tool call: building a whole board of scenes is a single batch.
MAX_OPS_PER_BATCH = 2000

# The sizes a node may be drawn at, in canvas units.
MIN_SIZE = 40
MAX_SIZE = 4000
# Coordinates beyond this are a bug, not a layout.
MAX_COORDINATE = 1_000_000

IMAGE_RESOLUTIONS = ("1K", "2K", "4K")
ASPECTS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
MAX_IMAGES_PER_NODE = 4
MIN_VIDEO_SECONDS = 2
MAX_VIDEO_SECONDS = 30

# A canvas's live changes are one event each; the stream keeps the last thousand (the
# Redis adapter's maxlen), and a client that falls further behind reloads the snapshot.
KEEP_ALIVE_SECONDS = 15.0
STREAM_MAX_SECONDS = 30 * 60.0
