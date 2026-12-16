import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from src.core.llm.domain import ToolCall

logger = logging.getLogger(__name__)

DENIED = (
    "The user denied this tool call. Do not retry it. Tell them what you were about to "
    "do and ask how they would like to proceed."
)

# What the user typed in the approval box. It is never dropped, whichever button they
# pressed: it usually asks for changes ("add music", "write the full name") and sometimes
# for something else altogether. The model works out which and acts on it.
REDIRECTED = (
    "NOT RUN -- the user did not let this call run as it was and wrote: {feedback}\n"
    "Nothing was made or spent. Do exactly what they wrote. If it asks for changes, apply EVERY "
    "one of them to this call (and to anything you planned or wrote before it that it touches) "
    "and make the call again: the user sees and approves the new one. If it asks for something "
    "else instead, do that and do not repeat this call. If a change cannot be done with your "
    "tools, say so plainly in your report rather than leaving it out silently."
)

UNKNOWN_TOOL = "No tool named {name} is available to you. Do not call it again."

NO_DESKTOP = (
    "{name} runs on the user's desktop, and there is no desktop connected to this run. "
    "Do not call it again; do the work with the tools you have, or say what you could "
    "not do."
)

TRUNCATED = "\n[truncated: {omitted} more characters. Narrow the request if you need the rest.]"

MAX_ERROR_CHARS = 500


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + TRUNCATED.format(omitted=len(text) - limit)


class ToolLocation(StrEnum):
    SERVER = "server"
    # The schema is offered to the model, but the call is carried out by the desktop app,
    # which posts the output back. The server never has a handler for it.
    DESKTOP = "desktop"


@dataclass(frozen=True)
class Tool:
    schema: type[BaseModel]
    handler: Callable[..., Any] | None = None
    requires_approval: bool = False
    preview: Callable[..., Any] | None = None
    describe: Callable[..., str] | None = None
    location: ToolLocation = ToolLocation.SERVER
    # Asks the user even where nobody is watching: a background worker suspends on it
    # instead of approving it itself. For calls that spend the user's money.
    always_ask: bool = False
    # Arguments the person approving may set themselves, and the values allowed for each --
    # which model draws an image, say. Their pick replaces what the model asked for. A
    # function of the call's arguments when they depend on it (the first value is the one
    # offered first); see choices_of.
    choices: Mapping[str, tuple[str, ...]] | Callable[..., Mapping[str, tuple[str, ...]]] = field(
        default_factory=dict
    )
    # Looks at the call's arguments BEFORE the user is asked (it may be async): a message
    # back means the call is refused with it, unasked, so nobody approves a call that cannot
    # work -- a video with no approved storyboard, a timeline with gaps. None lets it through.
    check: Callable[..., Any] | None = None

    @property
    def name(self) -> str:
        return self.schema.__name__

    @property
    def needs_client(self) -> bool:
        return self.requires_approval or self.location is ToolLocation.DESKTOP


@dataclass(frozen=True)
class ToolImage:
    """A picture a tool hands back for the model to look at -- a screenshot of the page it
    built, say. Base64, at a size the model reads without scaling it down itself."""

    base64: str
    mime_type: str = "image/png"


@dataclass(frozen=True)
class ToolOutput:
    """What a handler returns when it has pictures to show as well as text. A plain string
    is still the usual return. The pictures go to the model with the text; keep them for
    an assistant's own short loop (the page builder), since in a stored conversation each
    one would be resent with every later turn."""

    text: str
    images: tuple[ToolImage, ...] = ()


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    content: str
    failed: bool = False
    images: tuple[ToolImage, ...] = ()


@dataclass(frozen=True)
class Decision:
    approved: bool
    feedback: str = ""
    # What a desktop tool produced. Present only when the client ran the call itself.
    output: str | None = None
    failed: bool = False
    # What the approver picked among the tool's choices.
    args: Mapping[str, str] = field(default_factory=dict)

    @property
    def wants_changes(self) -> bool:
        """Approved, but with words to act on first: the call is sent back, not run."""
        return self.approved and bool(self.feedback.strip())

    def rejection_text(self) -> str:
        feedback = self.feedback.strip()
        return REDIRECTED.format(feedback=feedback) if feedback else DENIED


@dataclass(frozen=True)
class ClientRequest:
    call: ToolCall
    location: ToolLocation = ToolLocation.SERVER
    requires_approval: bool = False
    preview: Any | None = None
    detail: str | None = None
    choices: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # Put to the user even when they let everything else through on its own (auto mode).
    always_ask: bool = False


def choices_of(tool: Tool, args: Mapping[str, Any]) -> Mapping[str, tuple[str, ...]]:
    """What the approver may pick for this call."""
    if callable(tool.choices):
        try:
            return tool.choices(**args)
        except Exception:  # noqa: BLE001 -- no choice offered beats no question asked
            logger.warning("The choices of %s failed", tool.schema.__name__, exc_info=True)
            return {}
    return tool.choices


def chosen_args(tool: Tool, call: ToolCall, decision: Decision | None) -> dict[str, Any]:
    """The call's arguments with the approver's picks applied -- only for arguments the
    tool offers as choices, and only values it allows, so an approval cannot smuggle in
    anything else."""
    args = dict(call.args)
    for name, value in (decision.args if decision else {}).items():
        if value in choices_of(tool, call.args).get(name, ()):
            args[name] = value
    return args


class ClientActionRequired(Exception):
    def __init__(self, requests: tuple[ClientRequest, ...]) -> None:
        super().__init__(f"{len(requests)} tool call(s) awaiting the client")
        self.requests = requests
