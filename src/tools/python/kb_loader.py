"""Load and search the local Workbench knowledge base."""

import json
import logging
import re
from functools import cached_property
from pathlib import Path


LOGGER = logging.getLogger(__name__)
TOKEN_SEPARATOR = re.compile(r"[\s\-_/.,;:!?()[\]{}]+")


def _tokenize(text: str) -> list[str]:
    return [token for token in TOKEN_SEPARATOR.split(text.lower()) if token]


class KnowledgeBase:
    """Local Markdown guides and their searchable index."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @cached_property
    def entries(self) -> list[dict]:
        path = self.directory / "index.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            LOGGER.warning("Could not load KB index %s: %s", path, exc)
            return []

    def summary(self) -> str:
        """List the titles and descriptions of available guides."""
        if not self.entries:
            return "No KB entries found."
        lines = ["# Arma Reforger KB — Available Topics", ""]
        lines.extend(
            f"- **{entry['title']}**: {entry['description']}"
            for entry in self.entries
        )
        return "\n".join(lines)

    def search(self, query: str, limit: int) -> tuple[list, bool]:
        """Return matching guides or request the index summary."""
        if query.strip().lower() in {"", "index", "list"}:
            return [], True

        tokens = _tokenize(query)
        matches = []
        for entry in self.entries:
            title = _tokenize(entry["title"])
            description = _tokenize(entry["description"])
            score = sum(
                2 * (token in entry["keywords"]) + (token in title)
                + (token in description)
                for token in tokens
            )
            if score:
                matches.append((score, entry))
        if not matches:
            return [], True

        matches.sort(key=lambda match: match[0], reverse=True)
        patterns = (self.directory / "patterns").resolve()
        files = []
        for _, entry in matches[:limit]:
            path = (patterns / entry["path"]).resolve()
            if not path.is_relative_to(patterns):
                LOGGER.warning("KB guide lies outside %s: %s", patterns, path)
                continue
            try:
                body = path.read_bytes().decode("utf-8", errors="replace")
            except OSError as exc:
                LOGGER.warning("Could not read KB guide %s: %s", path, exc)
                continue
            files.append((entry["title"], body))
        return files, False
