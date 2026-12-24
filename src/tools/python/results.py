"""Helpers for text tool responses."""

import json

from mcp import ClientSession, types


def text_result(text: str, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)],
        isError=error,
    )


async def worker_data(worker: ClientSession, name: str, arguments: dict):
    """Read a structured reply from an internal worker service."""
    result = await worker.call_tool(name, arguments)
    content = result.content[0]
    if not isinstance(content, types.TextContent):
        raise ValueError(f"Unexpected response from {name}.")
    if result.isError:
        raise ValueError(content.text)
    return json.loads(content.text)
