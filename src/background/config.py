# The strongest model the user holds a key for, deliberately above the conversation
# assistant. This is the only agent that runs with nobody watching, it runs the deepest
# loop, and it writes the artifact the client actually opens -- model quality is the only
# guardrail on that path.
MODELS = ("claude-opus-5", "gpt-5.4")
TEMPERATURE = 0.5

# One step is one model reply, not one tool call. Headroom for work that is genuinely long
# rather than merely inefficient; the prompt handles the inefficient kind.
MAX_ITERATIONS = 80

# When the model cannot be reached mid-run (a rate limit, a timeout, a provider error), the
# worker waits and carries on from the same step instead of losing the run: first the time the
# provider asked for, else this much, doubling each time up to the cap. Past the attempts -- or for
# a reason waiting does not fix (no credit, a refused key) -- the run is kept and the task is
# parked, to be resumed.
LLM_WAIT_ATTEMPTS = 6
LLM_WAIT_SECONDS = 20
LLM_WAIT_MAX_SECONDS = 300

TASKS_FOLDER = "tasks"

# What a worker may use. No desktop tools (nobody is at the desktop), nothing destructive
# (it writes into its own task folder; delivery is the runtime's job), no background tools
# (workers must not spawn workers), and no preferences or history (a worker cannot ask,
# so it must not guess intent from old sessions or write standing rules nobody agreed to).
TOOLS = frozenset(
    {
        "ReadKnowledgeDocument",
        "ReadSkill",
        "ListProjects",
        "ListProjectFolder",
        "FindProjectFiles",
        "ReadProjectFile",
        "WriteProjectFile",
        "EditProjectFile",
        # puts an existing file into the task folder byte for byte (writes are confined to it)
        "CopyProjectPath",
        "CreateProjectFolder",
        "BuildHtmlPage",
        "HtmlToPdf",
        "HtmlToPng",
        # exact PDF and image edits: they only ever write new files
        "ReadPdf",
        "EditPdfPages",
        "MergePdfs",
        "PdfToImages",
        "ImagesToPdf",
        "InspectImage",
        "TransformImage",
        "AddTextToImage",
        "OverlayImage",
        "AddTextToVideo",
        "AddLogoToVideo",
        "AddSubtitlesToVideo",
        "ReframeVideo",
        "ComposeVideo",
        "RemoveVideoAudio",
        "ReadVideoTheme",
        # Always ask: the worker suspends on these until the user approves (see jobs.py).
        "GenerateImages",
        "EditImage",
        "GenerateVideo",
        "AnimateImage",
        "EditVideo",
        "LipSyncVideo",
        "DrawStoryboard",
        "CreateStoryboard",
        "RenderCodeVideo",
        "AddVoiceoverToVideo",
        "AddMusicToVideo",
        "WebSearch",
        "MapWebPages",
        "ExtractWebPages",
        "CrawlWebPages",
        "WebResearch",
        "TranscribeMedia",
        "SearchCXOperations",
        "DescribeCXOperation",
        "ExecuteCXOperation",
        "FetchCXDataset",
        "QueryCXDataset",
    }
)
