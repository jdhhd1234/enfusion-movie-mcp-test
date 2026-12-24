"""Validate the project path and report the Enfusion checks."""

from pathlib import Path

from mcp import ClientSession, types

from .project import resolve_project_path
from .results import text_result, worker_data


PRIVATE_MOD_CHECKS = "__enfusion_mod_checks"


async def mod_validate(
    worker: ClientSession, project_path: str, args: dict,
) -> types.CallToolResult:
    """Run the validate action of the public mod tool."""
    requested = args.get("projectPath")
    base = project_path
    if requested:
        try:
            base = str(resolve_project_path(Path(project_path), requested))
        except (OSError, ValueError, RuntimeError):
            return text_result(
                f'Invalid project path: "{requested}". Path must be within '
                f"the configured project directory ({project_path})."
            )
    if not base:
        return text_result(
            "No project path configured. Set ENFUSION_PROJECT_PATH "
            "environment variable or provide projectPath parameter.",
            error=True,
        )
    if not Path(base).exists():
        return text_result(f"Project directory not found: {base}", error=True)
    params = {"path": base}
    if "checks" in args:
        params["checks"] = args["checks"]
    try:
        report = await worker_data(worker, PRIVATE_MOD_CHECKS, params)
    except ValueError as exc:
        return text_result(str(exc), error=True)
    issues = report["issues"]
    lines = [f"## Validation Report: {Path(base).name or base}", ""]
    for level, title in (("error", "Errors"), ("warning", "Warnings"),
                         ("info", "Info")):
        items = [issue["message"] for issue in issues
                 if issue["level"] == level]
        if items:
            lines.append(f"### {title} ({len(items)})")
            lines.extend(f"- {item}" for item in items)
            lines.append("")
    if passed := report["passed"]:
        lines.append(f"### Passed ({len(passed)})")
        lines.extend(f"- {item}" for item in passed)
        lines.append("")
    if not any(item["level"] in {"error", "warning"} for item in issues):
        lines.append("All checks passed!")
    return text_result("\n".join(lines))
