"""Workbench launch, connection, state, and editor tools."""

from pathlib import Path

from mcp import ClientSession, types

from .results import text_result
from .workbench import call_workbench, message


async def wb_launch(worker: ClientSession, args: dict) -> types.CallToolResult:
    reply = await call_workbench(worker, "launch", args)
    failure = reply.failure("**Launch Failed**\n\n")
    if failure:
        return failure
    if reply.data["alreadyRunning"]:
        return reply.result(
            "**Workbench Already Running** — NET API is responding. "
            "All `wb_*` tools are available."
        )
    text = (
        "**Workbench Ready** — Launched, handler scripts installed, "
        "NET API responding. All `wb_*` tools are available."
    )
    if path := args.get("gprojPath"):
        directory = Path(path).resolve().parent
        text += (
            f"\n\nNote: Handler scripts were copied to {directory}/Scripts/"
            "WorkbenchGame/EnfusionMCP/. Call **wb_cleanup** with the mod "
            "directory path when done to remove them before publishing."
        )
    return reply.result(text)


async def wb_connect(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    probe = await call_workbench(worker, "ping")
    if not probe.data:
        return text_result(
            "**Connection Failed**\n\nCould not reach Workbench. Ensure:\n"
            "1. Arma Reforger Tools (Workbench) is running\n"
            "2. NET API is enabled: File > Options > General > Net API\n"
            "3. The EnfusionMCP handler addon is loaded in Workbench",
            error=True,
        )
    reply = await call_workbench(worker, "EMCP_WB_Ping")
    failure = reply.failure("**Connection Failed**\n\n")
    if failure:
        return failure
    lines = ["**Workbench Connected**\n", "- **Status:** Connected"]
    if mode := reply.data.get("mode"):
        lines.append(f"- **Mode:** {mode}")
    if info := reply.data.get("message"):
        lines.append(f"- **Info:** {info}")
    return reply.result("\n".join(lines))


async def wb_state(worker: ClientSession, args: dict) -> types.CallToolResult:
    reply = await call_workbench(worker, "EMCP_WB_GetState")
    failure = reply.failure("Error getting Workbench state: ")
    if failure:
        return failure
    state = reply.data
    lines = ["**Workbench State**\n"]
    if state.get("mode"):
        lines.append(f"- **Mode:** {state['mode']}")
    for key, label in (("entityCount", "Entity Count"),
                       ("selectedCount", "Selected")):
        if key in state:
            lines.append(f"- **{label}:** {state[key]}")
    selected = state.get("selectedNames")
    if isinstance(selected, list):
        names = ", ".join(name for name in selected
                          if isinstance(name, str) and name)
        if names:
            lines.append(f"- **Selected Entities:** {names}")
    if "currentSubScene" in state:
        lines.append(f"- **Sub-Scene:** {state['currentSubScene']}")
    if "isPrefabEditMode" in state:
        active = str(state["isPrefabEditMode"]).lower()
        lines.append(f"- **Prefab Edit Mode:** {active}")
    minimum = state.get("boundsMin")
    maximum = state.get("boundsMax")
    if minimum or maximum:
        lines.append(
            f"- **Terrain Bounds:** {minimum or '?'} to {maximum or '?'}")
    return reply.result("\n".join(lines) + message(state, "\n\n"))


async def wb_play(worker: ClientSession, args: dict) -> types.CallToolResult:
    reply = await call_workbench(
        worker, "EMCP_WB_EditorControl", {"action": "play", **args},
        mode="edit", action_label="start play mode",
    )
    return reply.failure("Error starting play mode: ") or reply.result(
        "**Play Mode Started**\n\nWorkbench is now compiling and entering "
        "game mode." + message(reply.data)
    )


async def wb_stop(worker: ClientSession, args: dict) -> types.CallToolResult:
    reply = await call_workbench(
        worker, "EMCP_WB_EditorControl", {"action": "stop"},
        mode="play", action_label="stop play mode",
    )
    return reply.failure("Error stopping play mode: ") or reply.result(
        "**Edit Mode Restored**\n\nWorkbench has returned to edit mode."
        + message(reply.data)
    )


async def wb_save(worker: ClientSession, args: dict) -> types.CallToolResult:
    path = args.get("path")
    params = {"action": "saveAs", "path": path} if path else {"action": "save"}
    reply = await call_workbench(
        worker, "EMCP_WB_EditorControl", params,
        mode="edit", action_label="save", timeout=30_000,
    )
    if reply.error and "timed out" in reply.error:
        return reply.result(
            "**Save Pending** — Workbench opened a save dialog that requires "
            "user confirmation. The world will be saved once the user clicks "
            "OK in Workbench. This is normal for worlds that haven't been "
            "saved before."
        )
    label = f"Saved as: {path}" if path else "World saved."
    return reply.failure("Error saving: ") or reply.result(
        f"**Save Complete**\n\n{label}" + message(reply.data)
    )


async def wb_open_resource(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    path = args["path"]
    reply = await call_workbench(
        worker, "EMCP_WB_EditorControl",
        {"action": "openResource", "path": path},
    )
    return reply.failure("Error opening resource: ") or reply.result(
        f"**Resource Opened**\n\nOpened: {path}" + message(reply.data)
    )


async def wb_reload(worker: ClientSession, args: dict) -> types.CallToolResult:
    params = {"target": args.get("target", "scripts")}
    reply = await call_workbench(worker, "EMCP_WB_Reload", params)
    if failure := reply.failure("Error reloading: "):
        return failure
    note = reply.data.get("message") or "Reload triggered."
    return reply.result(f"**Reload Complete**\n\n{note}")
