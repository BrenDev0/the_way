"""The server-side tools every assistant draws from.

Each slice builds its own tools from the run's ToolContext; this only puts them side by
side. An assistant takes the subset its job needs -- the conversation assistant adds the
desktop and background tools on top, the background worker keeps an allowlist.
"""

from src.assistants.context import ToolContext
from src.canvases import tools as canvas_tools
from src.core.tools.domain import Tool
from src.crm import tools as crm_tools
from src.exports import tools as export_tools
from src.html_pages import tools as html_tools
from src.images import tools as image_tools
from src.knowledge import tools as knowledge_tools
from src.media import tools as media_tools
from src.projects import tools as project_tools
from src.transcripts import tools as transcript_tools
from src.video import tools as video_tools
from src.web import tools as web_tools


def server_tools(context: ToolContext) -> dict[str, Tool]:
    return {
        **knowledge_tools.build(
            get_document_fn=context.ports.get_document_fn,
            get_document_text_fn=context.ports.get_document_text_fn,
            get_skill_fn=context.ports.get_skill_fn,
            organization_id=context.organization_id,
        ),
        **project_tools.build(context),
        **crm_tools.build(context),
        **web_tools.build(context),
        **html_tools.build(context),
        **export_tools.build(context),
        **media_tools.build(context),
        **transcript_tools.build(context),
        **(image_tools.build(context) if image_tools.available(context) else {}),
        **video_tools.build_local(context),
        **(video_tools.build(context) if video_tools.available(context) else {}),
        **canvas_tools.build(context),
    }


def unavailable(context: ToolContext) -> list[str]:
    """Integrations this user has no key for, so the assistant can say why it cannot do
    something rather than pretend the tools do not exist."""
    missing = []
    if not crm_tools.available(context):
        missing.append("CX (the CRM) -- no CX account has been set up for this organization")
    if not web_tools.available(context):
        missing.append("web search -- no web search key has been set up for this organization")
    if not image_tools.available(context):
        missing.append("image generation -- no OpenAI or fal key has been set up for this organization")
    if not video_tools.available(context):
        missing.append("video generation -- no fal key has been set up for this organization")
    if not video_tools.motion_available():
        missing.append("videos made from code -- the motion service has not been set up")
    return missing


async def knowledge_context(context: ToolContext) -> str:
    """The listing of the organization's skills, documents and library, for a run's prompt."""
    return await knowledge_tools.build_context(
        list_skills_fn=context.ports.list_skills_fn,
        list_documents_fn=context.ports.list_documents_fn,
        get_library_fn=context.ports.get_library_fn,
        list_tree_fn=context.ports.list_tree_fn,
        organization_id=context.organization_id,
    )
