"""Return matching guides from the bundled Workbench knowledge base."""

from mcp import types

from .kb_loader import KnowledgeBase
from .results import text_result


MAX_FILE_CHARS = 30_000


def wb_knowledge(
    knowledge: KnowledgeBase, arguments: dict,
) -> types.CallToolResult:
    """Find guides or list topics when the search has no results."""
    query = arguments["query"]
    files, use_index = knowledge.search(
        query, int(arguments.get("max_files", 2))
    )
    if use_index:
        return text_result(knowledge.summary())
    if not files:
        return text_result(
            f'No KB entries matched "{query}". '
            f"Showing all available topics:\n\n{knowledge.summary()}"
        )

    sections = []
    for title, content in files:
        if len(content) > MAX_FILE_CHARS:
            content = (
                content[:MAX_FILE_CHARS]
                + f"\n\n... (truncated at {MAX_FILE_CHARS:,} of "
                f"{len(content):,} chars — narrow the query to see the rest)"
            )
        sections.append(f"## {title}\n\n{content}")
    return text_result("\n\n---\n\n".join(sections))
