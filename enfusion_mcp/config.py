"""Configuration paths used by the Python tool implementations."""

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolPaths:
    """Filesystem roots for the project and documentation tools."""

    project_path: str
    workbench_path: str


def load_tool_paths() -> ToolPaths:
    """Apply package, user, and environment settings in order."""
    settings = {}
    home = Path.home()
    for path in (
        ROOT / "enfusion-mcp.config.json",
        home / ".enfusion-mcp" / "config.json",
    ):
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(config, dict):
                settings.update(config)
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            LOGGER.warning("Could not read configuration %s: %s", path, exc)

    default_project = (
        home / "Documents" / "My Games" / "ArmaReforgerWorkbench" / "addons"
    )
    project_path = os.getenv("ENFUSION_PROJECT_PATH") or settings.get(
        "projectPath", str(default_project)
    )
    default_workbench = (
        r"C:\Program Files (x86)\Steam\steamapps\common\Arma Reforger Tools"
    )
    workbench_path = os.getenv("ENFUSION_WORKBENCH_PATH") or settings.get(
        "workbenchPath", default_workbench
    )
    return ToolPaths(project_path or "", workbench_path or default_workbench)
