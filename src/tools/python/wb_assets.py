"""Workbench resource, prefab, and asset validation commands."""

import json

from mcp import ClientSession, types

from .results import text_result
from .workbench import call_workbench, message


def _json_value(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _resource_info(path: str, data: dict) -> str:
    lines = ["**Resource Info**\n", f"- **Path:** {path}"]
    fields = {"guid": "GUID", "type": "Type", "size": "Size",
              "lastModified": "Modified"}
    for key, label in fields.items():
        if data.get(key) or key == "size" and key in data:
            lines.append(f"- **{label}:** {data[key]}")
    dependencies = data.get("dependencies")
    if isinstance(dependencies, list):
        lines.append(f"\n### Dependencies ({len(dependencies)})")
        lines.extend(f"- {item}" for item in dependencies)
    for key, value in data.items():
        if key not in fields and key not in {"dependencies", "path"}:
            label = value if isinstance(value, str) else _json_value(value)
            lines.append(f"- **{key}:** {label}")
    return "\n".join(lines)


async def wb_resources(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    action, path = args["action"], args["path"]
    operation = "EMCP_WB_Resources"
    params = args
    if action == "getInfo":
        operation, params = "GetResourceInfo", {"path": path}
    mutating = action in {"register", "rebuild"}
    reply = await call_workbench(
        worker, operation, params, mode="edit" if mutating else None,
        action_label=f"{action} resource",
    )
    error_label = f'Error managing resource "{path}" ({action}): '
    if failure := reply.failure(error_label):
        return failure
    if action == "getInfo":
        return reply.result(_resource_info(path, reply.data))
    labels = {"register": "Registered resource",
              "rebuild": "Rebuilt resource database for",
              "open": "Opened resource"}
    return reply.result(
        f"**{labels[action]}: {path}**" + message(reply.data, "\n\n")
    )


async def wb_prefabs(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    action = args["action"]
    entity = args.get("entityName")
    template = args.get("templatePath")
    search = args.get("searchPath")
    mutating = action in {"createTemplate", "save"}
    operation = "EMCP_WB_Prefabs"
    params = {"action": action, "entityName": entity}
    if action == "getGuid":
        path = template or search
        if not path:
            return text_result(
                "Error: Provide `templatePath` (prefab resource path) "
                "for getGuid.", error=True,
            )
        operation, params = "GetPrefabGUID", {"path": path}
    elif action == "locate":
        if not search:
            return text_result(
                "Error: Provide `searchPath` for the locate action.",
                error=True,
            )
        operation, params = "LocatePrefabsFromPath", {"path": search}
    elif not entity:
        return text_result(
            f'Error: `entityName` is required for the "{action}" action.',
            error=True,
        )
    elif template and mutating:
        params["templatePath"] = template
    label = "create template" if action == "createTemplate" else "save prefab"
    reply = await call_workbench(
        worker, operation, params, mode="edit" if mutating else None,
        action_label=label,
    )
    if failure := reply.failure(f"Error with prefab operation ({action}): "):
        return failure
    data = reply.data
    if action == "getGuid":
        guid = data.get("guid") or data.get("GUID") or "(not found)"
        return reply.result(
            f"**Prefab GUID**\n\n- **Path:** {template or search}\n"
            f"- **GUID:** {guid}"
        )
    if action == "locate":
        prefabs = data.get("prefabs") or []
        if not prefabs:
            return reply.result(f"**No prefabs found** in: {search}")
        lines = [f"**Prefabs in {search}** ({len(prefabs)})\n"]
        for prefab in prefabs:
            name = prefab if isinstance(prefab, str) else (
                prefab.get("path") or prefab.get("name") or _json_value(prefab)
            )
            lines.append(f"- {name}")
        return reply.result("\n".join(lines))
    if action == "getAncestor":
        ancestor = data.get("ancestorPath") or "(none)"
        return text_result(
            f"**Ancestor Prefab**\n\n- **Entity:** {entity}\n"
            f"- **Ancestor:** {ancestor}"
        )
    if action == "createTemplate":
        path = template or data.get("path") or "(auto)"
        guid = f"\n- **GUID:** {data['guid']}" if data.get("guid") else ""
        return reply.result(
            f"**Template Created**\n\n- **Entity:** {entity}\n"
            f"- **Path:** {path}{guid}"
        )
    return reply.result(
        f"**Prefab Saved**\n\n- **Entity:** {entity}"
        + message(data, "\n- **Note:** ")
    )


async def wb_validate(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    path = args["path"]
    label = args["action"].capitalize()
    reply = await call_workbench(worker, f"{label}Validator", {"path": path})
    error_label = f'Error validating {args["action"]} "{path}": '
    if failure := reply.failure(error_label):
        return failure
    data = reply.data
    errors = data.get("errors") or []
    valid = data.get("valid", data.get("success", True)) and not errors
    outcome, status = ("Passed", "Valid") if valid else ("Failed", "Invalid")
    lines = [f"**{label} Validation {outcome}**\n", f"- **Path:** {path}",
             f"- **Status:** {status}"]
    for heading, items in (("Errors", errors),
                           ("Warnings", data.get("warnings") or [])):
        if items:
            lines.append(f"\n### {heading} ({len(items)})")
            for item in items:
                value = item if isinstance(item, str) else (
                    item.get("message") or _json_value(item)
                )
                lines.append(f"- {value}")
    if info := data.get("info"):
        lines.extend(("\n### Info", info if isinstance(info, str) else
                      json.dumps(info, ensure_ascii=False, indent=2)))
    return reply.result("\n".join(lines))
