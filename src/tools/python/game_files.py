"""Browse and read loose game files and PAK entries."""

import json
import os
from contextlib import suppress
from pathlib import Path

import anyio
from mcp import ClientSession, types

from .project import resolve_project_path
from .results import text_result, worker_data


PRIVATE_PAK_TOOL = "__enfusion_pak"
FILE_TYPES = {
    ".c": "script", ".et": "prefab", ".ct": "component", ".gproj": "project",
    ".conf": "config", ".meta": "meta", ".ent": "world", ".layer": "layer",
    ".st": "strings", ".edds": "texture", ".xob": "model",
    ".layout": "ui-layout", ".emat": "material", ".sounds": "sound",
}
TEXT_EXTENSIONS = {
    ".c", ".et", ".conf", ".gproj", ".ent", ".layer", ".st", ".layout",
    ".txt", ".json", ".xml", ".csv",
}
MAX_READ_BYTES = 512_000


async def pak_request(worker: ClientSession, operation: str, path: str = ""):
    """Read PAK service data using the same index as existing tools."""
    return await worker_data(worker, PRIVATE_PAK_TOOL, {
        "operation": operation, "path": path,
    })


def missing_game(game: str) -> types.CallToolResult:
    """Report a missing installation consistently across game tools."""
    return text_result(
        f"Base game not found at {game}. Set ENFUSION_GAME_PATH "
        "or ensure Arma Reforger is installed.", error=True,
    )


def _loose_entries(target: Path) -> dict[str, tuple[str, bool, int]]:
    entries = {}
    if target.exists():
        for entry in target.iterdir():
            if entry.name.startswith("."):
                continue
            directory = entry.is_dir() and not entry.is_symlink()
            size = 0
            if not directory:
                with suppress(OSError):
                    size = entry.stat().st_size
            entries[entry.name.lower()] = (entry.name, directory, size)
    return entries


def _size_label(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1_048_576:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1_048_576:.1f} MB"


async def game_browse(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    roots = await pak_request(worker, "roots")
    if not roots["data"]:
        return missing_game(roots["game"])
    base = Path(roots["data"])
    path = args.get("path", "")
    pattern = args.get("pattern", "").removeprefix("*").lower()
    try:
        target = resolve_project_path(base, path)
        entries = await anyio.to_thread.run_sync(_loose_entries, target)
        with suppress(ValueError):
            for item in await pak_request(worker, "list", path):
                name = item["name"]
                entries.setdefault(name.lower(), (
                    name, item["isDirectory"], item["size"]
                ))
        ordered = sorted(entries.values(), key=lambda item: (
            not item[1], item[0].lower()
        ))
        display_path = os.path.relpath(target, base.resolve())
        if display_path == ".":
            display_path = "(root)"
        lines = [f"Game: {roots['game']}", f"Path: {display_path}", ""]
        files = directories = 0
        for name, is_directory, size in ordered:
            if is_directory:
                directories += 1
                lines.append(f"  {name}/")
                continue
            extension = Path(name).suffix.lower()
            if pattern and extension != pattern:
                continue
            file_type = FILE_TYPES.get(extension)
            tag = f"[{file_type}]" if file_type else ""
            lines.append(f"  {name:40} {tag:12} {_size_label(size)}")
            files += 1
        lines.extend(("", f"Total: {files} files, {directories} directories"))
        return text_result("\n".join(lines))
    except (OSError, ValueError, RuntimeError) as exc:
        return text_result(f"Error browsing game files: {exc}", error=True)


def _file_message(path: str, size: int, body: str | None, packed: bool):
    if size > MAX_READ_BYTES:
        return text_result(
            f"File too large: {path} ({size / 1024:.0f} KB). "
            "Maximum readable size is 500 KB."
        )
    source = " (from .pak)" if packed else ""
    return text_result(f"// {path}{source}\n// {size} bytes\n\n{body}")


async def game_read(worker: ClientSession, args: dict) -> types.CallToolResult:
    roots = await pak_request(worker, "roots")
    if not roots["data"]:
        return missing_game(roots["game"])
    path = args["path"]
    try:
        target = resolve_project_path(Path(roots["data"]), path)
        extension = target.suffix.lower()
        if target.is_dir():
            return text_result(
                f'"{path}" is a directory. Use game_browse to list '
                "its contents."
            )
        if target.exists():
            size = target.stat().st_size
            if extension not in TEXT_EXTENSIONS:
                return text_result(
                    f"Binary file: {path} ({extension}, {size} bytes). "
                    "Only text files (.c, .et, .conf, etc.) can be read."
                )
            body = None
            if size <= MAX_READ_BYTES:
                async with await anyio.open_file(target, "rb") as stream:
                    data = await stream.read(MAX_READ_BYTES + 1)
                size = len(data)
                body = data.decode("utf-8", errors="replace")
            return _file_message(path, size, body, False)
        operation = "read" if extension in TEXT_EXTENSIONS else "stat"
        packed = await pak_request(worker, operation, path)
        if packed is None:
            return text_result(f"File not found: {path}", error=True)
        if extension not in TEXT_EXTENSIONS:
            return text_result(
                f"Binary file: {path} ({extension}). "
                "Only text files (.c, .et, .conf, etc.) can be read."
            )
        body = packed["text"]
        size = packed["size"] if body is None else len(
            body.encode("utf-16-le")
        ) // 2
        return _file_message(path, size, body, True)
    except (OSError, ValueError, RuntimeError) as exc:
        return text_result(f"Error reading game file: {exc}", error=True)
