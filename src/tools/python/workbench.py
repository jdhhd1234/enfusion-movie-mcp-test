"""Call the shared Workbench connection from native Python tools."""

import json

from mcp import ClientSession, types

from .results import text_result


PRIVATE_TOOL = "__enfusion_workbench"


class WorkbenchReply:
    """One Workbench response and the connection state at completion."""

    def __init__(self, response: dict) -> None:
        self.data = response.get("data")
        self.error = response.get("error")
        self.blocked = response.get("blocked")
        state = response.get("state", {})
        if not state.get("connected"):
            label = "disconnected"
        elif state.get("mode") in {"edit", "play"}:
            label = f"{state['mode']} mode"
        else:
            label = "connected (mode unknown)"
        self.footer = f"\n\n---\n`Workbench: {label}`"

    def result(self, text: str) -> types.CallToolResult:
        """Render a response with a connection footer."""
        return text_result(text + self.footer)

    def failure(self, label: str) -> types.CallToolResult | None:
        """Format a rejected operation or a failed Workbench request."""
        if self.blocked:
            return self.result(self.blocked)
        if self.error is not None:
            return text_result(f"{label}{self.error}{self.footer}", error=True)
        return None


async def call_workbench(
    worker: ClientSession,
    operation: str,
    params: dict | None = None,
    *,
    mode: str | None = None,
    action_label: str = "perform this action",
    timeout: int | None = None,
) -> WorkbenchReply:
    """Send a command through the shared Workbench connection."""
    arguments = {"operation": operation, "params": params or {}}
    if mode:
        arguments.update(mode=mode, actionLabel=action_label)
    if timeout:
        arguments["timeout"] = timeout
    response = await worker.call_tool(PRIVATE_TOOL, arguments)
    content = response.content[0]
    if not isinstance(content, types.TextContent):
        raise RuntimeError("Unexpected response from the Workbench worker.")
    if response.isError:
        return WorkbenchReply({"error": content.text})
    return WorkbenchReply(json.loads(content.text))


def message(data: dict, prefix: str = "\n") -> str:
    """Add a Workbench status message when the handler supplied one."""
    return f"{prefix}{data['message']}" if data.get("message") else ""
