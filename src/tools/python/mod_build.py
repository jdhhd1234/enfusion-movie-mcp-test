"""Run the Resource Manager build for an Arma Reforger addon."""

import os
import subprocess
from collections import deque
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import BinaryIO

import anyio
from mcp import types

from .results import text_result


WORKBENCH_EXE = "ArmaReforgerWorkbenchSteamDiag.exe"
BUILD_TIMEOUT = 300


def _append_log(
    lines: list[str], title: str, stream: BinaryIO, count: int,
) -> None:
    stream.seek(0)
    tail = deque(maxlen=count)
    total = 0
    for raw in stream:
        text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        tail.append(text)
        total += 1
    if not any(line.strip() for line in tail):
        return
    lines.extend(["", f"### {title}", "```"])
    if total > count:
        lines.append(f"... ({total - count} lines omitted)")
    lines.extend(tail)
    lines.append("```")


async def mod_build(
    workbench_path: str, arguments: dict,
) -> types.CallToolResult:
    """Run the build action of the public mod tool."""
    addon = arguments.get("addonName")
    if not addon:
        return text_result(
            "Missing required parameter for action 'build': addonName",
            error=True,
        )

    tools = Path(workbench_path)
    candidates = (tools / "Workbench" / WORKBENCH_EXE, tools / WORKBENCH_EXE)
    executable = next((path for path in candidates if path.is_file()), None)
    if executable is None:
        return text_result(
            f"Workbench not found at: {workbench_path}\n\n"
            f"{WORKBENCH_EXE} is required for building.\n\n"
            "Install Arma Reforger Tools from Steam, or set "
            "ENFUSION_WORKBENCH_PATH to the correct path.\n\n"
            'Note: You need the Diag version (opt into "Profiling Build" '
            "beta in Steam).", error=True,
        )

    output = arguments.get("outputPath") or str(
        (tools / "addons" / addon / "output").resolve()
    )
    command = ["-wbModule=ResourceManager", "-buildData",
               arguments.get("platform", "PC"), output, addon]
    for key in ("gprojPath", "filterPath"):
        if arguments.get(key):
            option = "-gproj" if key == "gprojPath" else "-filterPath"
            command.extend((option, arguments[key]))

    lines = [f"## Build Result: {addon}", ""]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    start = monotonic()
    with TemporaryFile() as stdout, TemporaryFile() as stderr:
        try:
            with anyio.fail_after(BUILD_TIMEOUT):
                result = await anyio.run_process(
                    [str(executable), *command],
                    stdout=stdout, stderr=stderr, check=False,
                    creationflags=flags,
                )
        except TimeoutError:
            lines.extend((
                f"**Status:** TIMEOUT (exceeded {BUILD_TIMEOUT}s limit)",
                "The build process was killed. Try building a smaller "
                "scope with filterPath.",
            ))
        except OSError as exc:
            return text_result(f"Error running build: {exc}", error=True)
        else:
            status = "SUCCESS" if result.returncode == 0 else (
                f"FAILED (exit code {result.returncode})"
            )
            lines.extend((f"**Status:** {status}",
                          f"**Build time:** {monotonic() - start:.1f}s"))
            if result.returncode == 0:
                lines.append(f"**Output:** {output}")
        lines.extend(("", f"**Command:** {WORKBENCH_EXE} {' '.join(command)}"))
        _append_log(lines, "Output", stdout, 100)
        _append_log(lines, "Errors", stderr, 50)
    return text_result("\n".join(lines))
