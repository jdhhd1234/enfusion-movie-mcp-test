"""Component, terrain, and layer tools for the active world."""

import json

from mcp import ClientSession, types

from .results import text_result
from .workbench import call_workbench, message


async def wb_component(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    action, name = args["action"], args["entityName"]
    component = args.get("componentClass")
    if action != "list" and not component:
        return text_result(
            f'Error: `componentClass` is required for the "{action}" action.',
            error=True,
        )
    params = dict(args)
    if not component:
        params.pop("componentClass", None)
    reply = await call_workbench(
        worker, "EMCP_WB_Components", params,
        mode=None if action == "list" else "edit",
        action_label=f"{action} component",
    )
    if failure := reply.failure(f'Error managing component on "{name}": '):
        return failure
    if action == "list":
        components = reply.data.get("components") or []
        if not components:
            return reply.result(f"**{name}** has no components.")
        lines = [f"**Components on {name}** ({len(components)})\n"]
        for index, item in enumerate(components):
            label = item.get("className") or item.get("type") or "Unknown"
            count = item.get("propertyCount")
            detail = f" ({count} properties)" if count else ""
            lines.append(f"{index}. **{label}**{detail}")
        return reply.result("\n".join(lines))
    label = "Added" if action == "add" else "Removed"
    return reply.result(
        f"**Component {label}**\n\n- **Entity:** {name}\n"
        f"- **Component:** {component}" + message(reply.data, "\n- **Note:** ")
    )


async def wb_terrain(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    action = args["action"]
    if action == "getHeight" and not {"x", "z"} <= args.keys():
        return text_result(
            "Error: `x` and `z` coordinates are required for getHeight.",
            error=True,
        )
    params = {key: str(value) for key, value in args.items()}
    reply = await call_workbench(worker, "EMCP_WB_Terrain", params)
    if failure := reply.failure("Error querying terrain: "):
        return failure
    data = reply.data
    if action == "getHeight":
        height = data.get("height")
        if height is None:
            height = data.get("y", "unknown")
        return reply.result(
            f"**Terrain Height**\n\n- **Position:** ({args['x']}, {args['z']})"
            f"\n- **Height (Y):** {height}"
        )
    fields = {
        "minX": "Min X", "minZ": "Min Z", "maxX": "Max X", "maxZ": "Max Z",
        "sizeX": "Size X", "sizeZ": "Size Z", "gridSize": "Grid Size",
    }
    lines = [f"- **{label}:** {data[key]}" for key, label in fields.items()
             if key in data]
    return reply.result("**World Bounds**\n\n" + (
        "\n".join(lines) if lines else json.dumps(data, indent=2)
    ))


def _layers_report(data: dict, sub_scene: int) -> str:
    layers = data.get("layers") or []
    if not layers:
        return "**No layers found.**"
    lines = [f"**Layers** (SubScene {sub_scene})\n"]
    for layer in layers:
        path = layer.get("path") or layer.get("name") or "(unnamed)"
        flags = [label for label, present in (
            ("ACTIVE", layer.get("active")), ("LOCKED", layer.get("locked")),
            ("HIDDEN", layer.get("visible") is False),
        ) if present]
        suffix = f" [{', '.join(flags)}]" if flags else ""
        if "entityCount" in layer:
            suffix += f" ({layer['entityCount']} entities)"
        lines.append(f"- {path}{suffix}")
    if active := data.get("activeLayer"):
        lines.append(f"\nActive layer: **{active}**")
    return "\n".join(lines)


async def wb_layers(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    action = args["action"]
    sub_scene = args.get("subScene", 0)
    params = {"action": action, "subScene": sub_scene}
    keys = ("layerPath", "name", "parentPath")
    params.update({key: args[key] for key in keys if args.get(key)})
    if "visible" in args:
        params["visible"] = args["visible"]
    mutating = action in {"create", "delete", "rename", "toggleLock"}
    reply = await call_workbench(
        worker, "EMCP_WB_Layers", params,
        mode="edit" if mutating else None, action_label=f"{action} layer",
    )
    if failure := reply.failure(f"Error managing layers ({action}): "):
        return failure
    data = reply.data
    if action == "list":
        return reply.result(_layers_report(data, sub_scene))
    path = args.get("layerPath")
    if action in {"isVisible", "getInfo"}:
        lines = [f"**Layer {path or data.get('layerID')}**\n"]
        fields = {"layerVisible": "Visible", "layerLocked": "Locked",
                  "layerActive": "Active", "layerEntityCount": "Entities",
                  "layerID": "Layer ID"}
        for key, label in fields.items():
            if key in data:
                value = data[key]
                value = str(value).lower() if isinstance(
                    value, bool) else value
                lines.append(f"- **{label}:** {value}")
        return reply.result("\n".join(lines))
    if action == "toggleLock":
        state = "locked" if data.get("layerLocked") else "unlocked"
        return reply.result(
            f'**Layer Lock Toggled**\n\nLayer "{path}" is now {state}'
        )
    name = args.get("name") or "(unnamed)"
    parent = args.get("parentPath")
    visible = "visible" if args.get("visible") else "hidden"
    location = f" under {parent}" if parent else ""
    labels = {
        "create": f'Created layer "{name}"{location}',
        "delete": f'Deleted layer "{path}"',
        "rename": f'Renamed layer "{path}" to "{name}"',
        "setActive": f'Set active layer to "{path}"',
        "setVisibility": f'Set "{path}" visibility to {visible}',
        "lock": f'Locked layer "{path}"', "unlock": f'Unlocked layer "{path}"',
    }
    text = "**Layer Updated**\n\n" + labels[action] + message(data)
    return reply.result(text)
