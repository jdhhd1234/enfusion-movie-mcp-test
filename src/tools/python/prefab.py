"""Inspect prefab ancestry and create prefabs using the recipes."""

import re
from pathlib import Path

import anyio
from mcp import ClientSession, types

from .project import RESERVED_NAME, resolve_project_path
from .results import text_result, worker_data


PRIVATE_PREFAB_TOOL = "__enfusion_prefab"


def _valid_name(name: str) -> None:
    if not name.strip():
        raise ValueError("Filename must not be empty")
    if ".." in name:
        raise ValueError("Filename must not contain '..'")
    if re.search(r"[/\\]", name):
        raise ValueError("Filename must not contain path separators (/ or \\)")
    if re.search(r'[<>:"|?*]', name):
        raise ValueError("Filename contains invalid characters")
    if RESERVED_NAME.match(name):
        raise ValueError(f"Filename uses reserved name: {name}")
    if name.endswith((".", " ")):
        raise ValueError(
            f'Filename must not end with a dot or space: "{name}"'
        )


async def _ancestry(worker: ClientSession, path: str, args: dict) -> dict:
    parameters = {"operation": "ancestry", "path": path}
    if "projectPath" in args:
        parameters["projectPath"] = args["projectPath"]
    return await worker_data(worker, PRIVATE_PREFAB_TOOL, parameters)


async def prefab_inspect(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    """Describe the full ancestry and merged component overrides."""
    path = args.get("path")
    if not path:
        return text_result(
            "Error: 'path' is required for action=inspect", error=True
        )
    try:
        data = await _ancestry(worker, path, args)
    except ValueError as exc:
        return text_result(f"Error: {exc}", error=True)

    levels = data["levels"]
    warnings = data["warnings"]
    if not levels:
        detail = "\n".join(warnings) or "File not found."
        return text_result(f"Could not read prefab: {path}\n{detail}",
                           error=True)
    lines = ["=== Prefab Inheritance Chain ==="]
    last = len(levels) - 1
    for level in levels:
        tag = "  ← this file" if level["depth"] == last else ""
        lines.append(f"  [{level['depth']}] {level['path']}  "
                     f"[{level['entityClass']}]{tag}")
    if warnings:
        lines.append("")
        lines.extend(f"  WARNING: {item}" for item in warnings)
    if dependencies := data["dependencies"]:
        lines.extend(("", "=== Component Dependency Warnings ==="))
        lines.extend(f"  WARNING: {item}" for item in dependencies)
    lines.extend(("", "=== Merged Components ==="))
    if not data["merged"]:
        lines.append("  (no components found in chain)")
    for entry in data["merged"]:
        component = entry["comp"]
        source = entry["source"]
        tag = "← this file" if source["depth"] == last else (
            f"inherited from [{source['depth']}]: {source['path']}"
        )
        lines.extend(("", f"[{component['typeName']} "
                      f"{{{component['guid']}}}]  {tag}"))
        lines.extend(f"  {line}" for line in component["rawBody"].split("\n")
                     if line.strip())
    if args.get("include_raw"):
        lines.extend(("", "=== Raw File Contents ==="))
        lines.extend(f"\n--- [{level['depth']}] {level['path']} ---\n"
                     f"{level['rawContent']}" for level in levels)
    return text_result("\n".join(lines))


def _notes(data: dict) -> str:
    notes = []
    if checklist := data["notes"]:
        notes.extend(("", "", "Required follow-up:"))
        notes.extend(f"[ ] {item}" for item in checklist)
    if dependencies := data["dependencies"]:
        notes.extend(("", "", "Component dependency warnings:"))
        notes.extend(f"  WARNING: {item}" for item in dependencies)
    return "\n".join(notes)


async def _generation(worker: ClientSession, args: dict) -> tuple[dict, str]:
    keys = ("name", "prefabType", "variant", "parentPrefab", "components",
            "description")
    params = {key: args[key] for key in keys if key in args}
    params["operation"] = "generate"
    note = ""
    if args.get("parentPrefab") and args.get("includeAncestry", True):
        data = await _ancestry(worker, args["parentPrefab"], args)
        warnings = "; ".join(data["warnings"])
        if data["levels"]:
            components = [entry["comp"] for entry in data["merged"]]
            params["ancestorComponents"] = [
                {"type": item["typeName"], "guid": item["guid"],
                 "properties": {}} for item in components
            ]
            note = (
                f"\n\nAncestry resolved: {len(data['levels'])} ancestor "
                f"level(s), {len(components)} inherited component(s) "
                "pre-populated."
            )
            if warnings:
                note += f"\nWarnings: {warnings}"
        else:
            note = (
                "\n\nAncestry resolution unavailable (game files not found). "
                "Using recipe defaults."
            )
            if warnings:
                note += f" Warnings: {warnings}"
    return await worker_data(worker, PRIVATE_PREFAB_TOOL, params), note


def _write_new(root: str, relative: str, content: str) -> bool:
    target = resolve_project_path(Path(root), relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(content.encode("utf-8"))
    except FileExistsError:
        return False
    return True


async def prefab_create(
    worker: ClientSession, project_path: str, args: dict,
) -> types.CallToolResult:
    """Generate a prefab and write it if the target is new."""
    for key in ("name", "prefabType"):
        if not args.get(key):
            return text_result(
                f"Error creating prefab: '{key}' is required for "
                "action=create",
                error=True,
            )
    try:
        _valid_name(args["name"])
        data, ancestry = await _generation(worker, args)
        if error := data.get("recipeError"):
            return text_result(f"Error loading recipe: {error}", error=True)
        content = data["content"]
        body = f"\n\n```\n{content}\n```" + _notes(data)
        root = args.get("projectPath") or project_path
        if not root:
            return text_result(
                "Generated prefab (no project path configured — not written "
                f"to disk):{body}\n\nSet ENFUSION_PROJECT_PATH to write "
                f"files automatically.{ancestry}"
            )
        relative = f"{data['directory']}/{data['file']}"
        wrote = await anyio.to_thread.run_sync(
            _write_new, root, relative, content
        )
        if not wrote:
            return text_result(
                f"File already exists: {relative}\n\nGenerated content "
                f"(not written):{body}{ancestry}"
            )
        variant = args.get("variant")
        tag = f" (variant: {variant})" if variant else ""
        return text_result(
            f"Prefab created: {relative}\nType: {args['prefabType']}{tag}"
            f"{body}{ancestry}"
        )
    except (OSError, ValueError, RuntimeError) as exc:
        return text_result(f"Error creating prefab: {exc}", error=True)


async def prefab(
    worker: ClientSession, project_path: str, args: dict,
) -> types.CallToolResult:
    """Dispatch the two supported prefab actions."""
    if args["action"] == "create":
        return await prefab_create(worker, project_path, args)
    return await prefab_inspect(worker, args)
