"""Write text files under the configured project root."""

import re
from pathlib import Path

from mcp import types

from .results import text_result


RESERVED_NAME = re.compile(
    r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)", re.IGNORECASE
)


def resolve_project_path(base: Path, path: str) -> Path:
    """Resolve a user-provided path within the project root."""
    if ".." in path:
        raise ValueError(
            "Path traversal not allowed: '..' segments are blocked"
        )
    for segment in re.split(r"[/\\]+", path):
        if segment in {"", "."}:
            continue
        if RESERVED_NAME.match(segment):
            raise ValueError(
                f'Path segment uses a reserved device name: "{segment}"'
            )
        if segment.endswith((".", " ")):
            raise ValueError(
                f'Path segment ends with a dot or space: "{segment}"'
            )
    root = base.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(
            "Path traversal not allowed: resolved path is outside project"
        )
    return resolved


def project_write(
    configured_path: str, arguments: dict,
) -> types.CallToolResult:
    """Implement the write action of the public project tool."""
    base = arguments.get("projectPath") or configured_path
    if not base:
        return text_result(
            "No project path configured. Set ENFUSION_PROJECT_PATH "
            "environment variable or provide projectPath parameter.",
            error=True,
        )
    path = arguments.get("path")
    if not path:
        return text_result(
            "action='write' requires a 'path' parameter.", error=True
        )
    if "content" not in arguments:
        return text_result(
            "action='write' requires a 'content' parameter.", error=True
        )

    try:
        target = resolve_project_path(Path(base), path)
        if arguments.get("createDirectories", True):
            target.parent.mkdir(parents=True, exist_ok=True)
        size = target.write_bytes(arguments["content"].encode("utf-8"))
        return text_result(f"File written: {path} ({size} bytes)")
    except (OSError, ValueError, RuntimeError) as exc:
        return text_result(f"Error writing file: {exc}", error=True)
