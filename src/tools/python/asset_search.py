"""Index and search loose and archived game assets."""

import os
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import anyio
from mcp import ClientSession, types

from .game_files import missing_game, pak_request
from .results import text_result


TYPE_FILTER = {
    "prefab": ".et", "model": ".xob", "texture": ".edds", "script": ".c",
    "config": ".conf", "material": ".emat", "layout": ".layout",
}
ASSET_EXTENSIONS = {*TYPE_FILTER.values(), ".sounds"}
GUID_PATTERN = re.compile(r'\{([0-9A-Fa-f]{16})\}([^\s"]+\.et)')


def _walk(directory: Path, *, include_hidden: bool) -> Iterator[Path]:
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if not include_hidden and entry.name.startswith("."):
                    continue
                path = Path(entry.path)
                if entry.is_dir(follow_symlinks=False):
                    yield from _walk(path, include_hidden=include_hidden)
                else:
                    yield path
    except OSError:
        return


def _loose_index(root: Path) -> tuple[list[str], dict[str, str], int]:
    paths = [path.relative_to(root).as_posix()
             for path in _walk(root, include_hidden=False)
             if path.suffix.lower() in ASSET_EXTENSIONS]
    guids = {}
    catalogs = 0
    for path in _walk(root, include_hidden=True):
        if (path.suffix.lower() != ".conf"
                or "entitycatalog" not in str(path.parent).lower()):
            continue
        catalogs += 1
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for guid, prefab in GUID_PATTERN.findall(body):
            guids[prefab.replace("\\", "/").lower()] = guid.upper()
    return paths, guids, catalogs


def _score(path: str, query: str, extension: str) -> int:
    filename = path.rsplit("/", 1)[-1]
    if filename in {query, query + extension}:
        return 100
    if filename.startswith(query):
        return 80
    if query in filename:
        return 60
    return 30 if query in path else 0


class AssetSearch:
    """Cache the session's asset index until a refresh is requested."""

    def __init__(self, worker: ClientSession) -> None:
        self.worker = worker
        self.lock = anyio.Lock()
        self.root = None
        self.index = []
        self.diagnostic = ""

    async def _load(self, root: str) -> None:
        paths, guids, catalogs = await anyio.to_thread.run_sync(
            _loose_index, Path(root)
        )
        seen = {path.lower() for path in paths}
        for path in await pak_request(self.worker, "paths"):
            extension = PurePosixPath(path).suffix.lower()
            if path.lower() not in seen and extension in ASSET_EXTENSIONS:
                paths.append(path)
        entries = []
        for path in paths:
            extension = PurePosixPath(path).suffix.lower()
            guid = None
            if extension == ".et":
                key = path.lower()
                guid = guids.get(key) or guids.get(key.partition("/")[2])
            entries.append((path, extension, guid))
        self.index = entries
        self.diagnostic = (
            f"{len(guids)} GUIDs from {catalogs} catalogs (loose files)"
        )
        self.root = root

    async def search(self, args: dict) -> types.CallToolResult:
        """Rank matching assets by filename and include prefab GUIDs."""
        roots = await pak_request(self.worker, "roots")
        root = roots["data"]
        if not root:
            return missing_game(roots["game"])
        query = args["query"]
        category = args.get("type", "any")
        limit = int(args.get("limit", 20))
        try:
            async with self.lock:
                if self.root != root or args.get("refresh"):
                    await self._load(root)
                index, diagnostic = self.index, self.diagnostic
        except (OSError, ValueError, RuntimeError) as exc:
            return text_result(f"Error searching assets: {exc}", error=True)

        allowed = TYPE_FILTER.get(category)
        matches = []
        for path, extension, guid in index:
            if allowed and extension != allowed:
                continue
            score = _score(path.lower(), query.lower(), extension)
            if score:
                matches.append((score, path, guid))
        matches.sort(key=lambda match: match[0], reverse=True)
        if not matches:
            label = f"{category} " if category != "any" else ""
            return text_result(
                f'No {label}assets found matching "{query}". '
                f"Index contains {len(index)} files."
            )

        details = (
            f"GUIDs:{diagnostic}|basePath:{root}|gamePath:{roots['game']}"
            f"|indexSize:{len(index)}"
        )
        total = len(matches)
        label = "match" if total == 1 else "matches"
        shown = matches[:limit]
        summary = f"Found {total} {label} (showing {len(shown)})"
        lines = [f"{summary} [{details}]:\n"]
        for _, path, guid in shown:
            if guid:
                path = f"{{{guid}}}{path.partition('/')[2] or path}"
            lines.append(f"  {path}")
        if total > limit:
            lines.append(f"\n  ... and {total - limit} more results")
        return text_result("\n".join(lines))
