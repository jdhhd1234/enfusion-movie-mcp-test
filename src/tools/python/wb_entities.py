"""Create, delete, list, inspect, and modify World Editor entities."""

import json
from math import isfinite

from mcp import ClientSession, types

from .results import text_result
from .workbench import call_workbench, message


READ_ONLY_ACTIONS = {
    "getProperty", "listProperties", "listArrayItems", "getWorldTransform",
    "makeVisible",
}
VALUE_ACTIONS = {
    "move", "rotate", "rename", "reparent", "addArrayItem", "setObjectClass",
}


async def wb_entity_create(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    params = {"prefab": args["prefab"]}
    params.update({key: value for key, value in args.items() if value})
    reply = await call_workbench(
        worker, "EMCP_WB_CreateEntity", params,
        mode="edit", action_label="create entity",
    )
    if failure := reply.failure("Error creating entity: "):
        return failure
    lines = ["**Entity Created**\n"]
    if name := reply.data.get("name"):
        lines.append(f"- **Name:** {name}")
    lines.append(f"- **Prefab:** {args['prefab']}")
    for key, label in (("position", "Position"), ("rotation", "Rotation"),
                       ("layerPath", "Layer")):
        if value := args.get(key):
            lines.append(f"- **{label}:** {value}")
    if entity_id := reply.data.get("id"):
        lines.append(f"- **ID:** {entity_id}")
    return reply.result("\n".join(lines))


async def wb_entity_delete(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    name = args["name"]
    reply = await call_workbench(
        worker, "EMCP_WB_DeleteEntity", args,
        mode="edit", action_label="delete entity",
    )
    return reply.failure(f'Error deleting entity "{name}": ') or reply.result(
        f"**Entity Deleted**\n\nRemoved entity: {name}"
    )


async def wb_entity_list(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    params = {"offset": 0, "limit": 50, **args}
    if not params.get("nameFilter"):
        params.pop("nameFilter", None)
    reply = await call_workbench(worker, "EMCP_WB_ListEntities", params)
    if failure := reply.failure("Error listing entities: "):
        return failure
    data = reply.data
    entities = data.get("entities") or []
    offset = data.get("offset", 0)
    total = data.get("totalCount", data.get("total", len(entities)))
    lines = [f"**Entities** (showing {len(entities)} of {total}, "
             f"offset {offset})\n"]
    for number, entity in enumerate(entities, int(offset) + 1):
        name = entity.get("name") or "(unnamed)"
        prefab = f" [{entity['prefab']}]" if entity.get("prefab") else ""
        position = f" at {entity['position']}" if entity.get(
            "position") else ""
        lines.append(f"{number}. **{name}**{prefab}{position}")
    remaining = total - offset - len(entities)
    if remaining > 0:
        lines.append(f"\n*{remaining} more entities not shown. "
                     "Use offset/limit to paginate.*")
    return reply.result("\n".join(lines))


async def wb_entities_in_bounds(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    """Return entity origins inside an inclusive XZ or XYZ box."""
    lower, upper = args["min"], args["max"]
    if len(lower) != len(upper):
        return text_result("Use the same axes for min and max.", error=True)
    if not all(isfinite(value) for value in lower + upper):
        return text_result("Bounds must be finite numbers.", error=True)
    if any(start > end for start, end in zip(lower, upper)):
        return text_result("Each min must be at most its max.", error=True)

    # Avoid automatic handler installation on a read-only query.
    probe = await call_workbench(worker, "ping")
    if not probe.data:
        return text_result(
            "Workbench handlers unavailable. Open the target addon with "
            "wb_launch and check wb_connect before querying the world.",
            error=True,
        )

    axes = (0, 2) if len(lower) == 2 else (0, 1, 2)
    objects = []
    unresolved = 0
    offset = 0
    total = None
    while total is None or offset < total:
        reply = await call_workbench(
            worker, "EMCP_WB_ListEntities", {"offset": offset, "limit": 1000}
        )
        if failure := reply.failure("Error querying entity positions: "):
            return failure
        page = reply.data
        entries = page.get("entities")
        count = page.get("totalCount", page.get("total"))
        if total is None:
            total = count
        if (
            not isinstance(total, int) or total < 0 or count != total
            or page.get("offset", offset) != offset
            or not isinstance(entries, list) or offset + len(entries) > total
            or (not entries and offset < total)
        ):
            return text_result(
                "Incomplete entity list or world changed during the query. "
                "Retry with a stable world.", error=True,
            )
        for entry in entries:
            raw = entry.get("position")
            if not entry.get("positionKnown", True) or not isinstance(
                raw, str
            ):
                unresolved += 1
                continue
            try:
                position = [float(value) for value in raw.split()]
            except ValueError:
                unresolved += 1
                continue
            if len(position) != 3 or not all(map(isfinite, position)):
                unresolved += 1
                continue
            if all(start <= position[axis] <= end
                   for axis, start, end in zip(axes, lower, upper)):
                obj = {
                    "name": entry.get("name", ""),
                    "class": entry.get("className", ""),
                    "position": position,
                }
                if "editorIndex" in entry:
                    obj["index"] = entry["editorIndex"]
                if "positionKnown" not in entry and not any(position):
                    # Older handlers use zero for unknown positions.
                    obj["originUnverified"] = True
                objects.append(obj)
        offset += len(entries)

    result = {
        "bounds": {"min": lower, "max": upper},
        "axes": "XZ" if len(axes) == 2 else "XYZ",
        "count": len(objects),
        "unresolved": unresolved,
        "objects": objects,
    }
    return types.CallToolResult(
        content=[types.TextContent(
            type="text",
            text=json.dumps(result, ensure_ascii=False, separators=(",", ":")),
        )],
        structuredContent=result,
    )


async def wb_entity_inspect(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    params = dict(args)
    if not params.get("name"):
        params.pop("name", None)
    if not params:
        return text_result(
            "Error: Provide either `name` or `index` to identify the entity.",
            error=True,
        )
    reply = await call_workbench(worker, "EMCP_WB_GetEntity", params)
    if failure := reply.failure("Error inspecting entity: "):
        return failure
    data = reply.data
    name = data.get("name") or args.get("name") or f"index {args['index']}"
    lines = [f"**Entity: {name}**\n"]
    fields = {
        "name": "Name", "prefab": "Prefab", "className": "Class",
        "position": "Position", "rotation": "Rotation", "layerPath": "Layer",
        "parentName": "Parent",
    }
    for key, label in fields.items():
        if value := data.get(key):
            lines.append(f"- **{label}:** {value}")
    if components := data.get("components"):
        lines.append(f"\n### Components ({len(components)})")
        for index, component in enumerate(components):
            label = component.get("className") or component.get("type")
            lines.append(f"{index}. {label or 'Unknown'}")
    if children := data.get("children"):
        lines.append(f"\n### Children ({len(children)})")
        lines.extend(
            f"- {child.get('name') or 'unnamed'}" for child in children)
    return reply.result("\n".join(lines))


def _modified_label(args: dict) -> str:
    action = args["action"]
    value = args.get("value", "")
    path = args.get("propertyPath")
    key = args.get("propertyKey")
    field = path or key or "property"
    property_key = key or "property"
    path_prefix = path + "." if path else ""
    array = key or "array"
    index = args.get("memberIndex", -1)
    labels = {
        "move": f"Moved to {value}", "rotate": f"Rotated to {value}",
        "rename": f'Renamed to "{value}"',
        "reparent": f'Reparented to "{value}"',
        "setProperty": f"Set {field} = {value}",
        "clearProperty": f"Cleared {field}",
        "getProperty": f"Got {path_prefix}{property_key}",
        "listArrayItems": f"Listed array items in '{array}'",
        "addArrayItem": f"Added '{value}' to '{array}' at index {index}",
        "removeArrayItem": f"Removed index {index} from '{array}'",
        "setObjectClass": f"Changed class of '{property_key}' to '{value}'",
        "makeVisible": f"Scrolled to {args['name']}",
    }
    return labels.get(action, action)


async def wb_entity_modify(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    name, action = args["name"], args["action"]
    value = args.get("value", "")
    if (action in VALUE_ACTIONS and not value.strip()) or (
        action == "setProperty" and "value" not in args
    ):
        return text_result(
            f'Error: "value" parameter is required for the "{action}" action.',
            error=True,
        )
    params = {"name": name, "action": action}
    mutating = action not in READ_ONLY_ACTIONS
    if mutating:
        params["value"] = value
    for key in ("propertyKey", "propertyPath"):
        if args.get(key):
            params[key] = args[key]
    if action in {"addArrayItem", "removeArrayItem"}:
        params["memberIndex"] = args.get("memberIndex", -1)
    reply = await call_workbench(
        worker, "EMCP_WB_ModifyEntity", params,
        mode="edit" if mutating else None, action_label="modify entity",
    )
    if failure := reply.failure(f'Error modifying entity "{name}": '):
        return failure
    props = reply.data.get("properties") or []
    if action == "getWorldTransform":
        values = {item.get("name"): item.get("value") for item in props}
        position = str(values.get("position") or "").strip() or "(unknown)"
        rotation = str(values.get("rotation") or "").strip() or "(unknown)"
        return reply.result(
            f"**Transform: {name}**\n\n- **Position:** {position}\n"
            f"- **Rotation:** {rotation}"
        )
    if action == "listProperties":
        if not props:
            return reply.result("**No properties found.**")
        path = args.get("propertyPath")
        title = f"Properties of {path}" if path else "Properties"
        lines = [f"**{title}** ({len(props)})\n", "| Property | Value |",
                 "|---|---|"]
        lines.extend(f"| {item.get('name', '(unnamed)')} | "
                     f"{item.get('value') or ''} |" for item in props)
        return reply.result("\n".join(lines))
    return reply.result(
        f"**Entity Modified**\n\n- **Entity:** {name}\n"
        f"- **Action:** {_modified_label(args)}"
        + message(reply.data, "\n- **Note:** ")
    )
