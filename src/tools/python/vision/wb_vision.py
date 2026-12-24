"""Save Workbench screenshot pixels as a NumPy array."""

import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import anyio
import numpy as np
from mcp import ClientSession, types
from PIL import Image

from ..results import text_result
from ..workbench import call_workbench


def _read_pixels(path: Path) -> tuple[np.ndarray, str | None]:
    with Image.open(path, formats=("BMP", "PNG")) as image:
        return np.array(image.convert("RGB"), dtype=np.uint8), image.format


async def _wait_for_capture(path: Path) -> tuple[Path, np.ndarray, str | None]:
    # Workbench may append .png and write after returning from NET API.
    candidates = (path.with_suffix(".png"), path, path.with_suffix(".bmp"))
    with anyio.move_on_after(5):
        while True:
            for candidate in candidates:
                try:
                    pixels, image_format = await anyio.to_thread.run_sync(
                        _read_pixels, candidate
                    )
                except OSError:
                    continue
                return candidate, pixels, image_format
            await anyio.sleep(0.1)
    raise TimeoutError(f"No readable capture appeared for {path} within 5 s.")


def _save_capture(
    source: Path, pixels: np.ndarray, image_format: str | None, output: Path,
) -> None:
    with TemporaryDirectory(prefix=".wb-vision-", dir=output.parent) as tmp:
        staged_array = Path(tmp) / "capture.npy"
        staged_bitmap = Path(tmp) / "capture.bmp"
        if image_format == "BMP":
            copyfile(source, staged_bitmap)
        else:
            Image.fromarray(pixels).save(staged_bitmap, format="BMP")
        np.save(staged_array, pixels, allow_pickle=False)
        staged_bitmap.replace(output.with_suffix(".bmp"))
        staged_array.replace(output)


async def wb_vision_screenshot(
    worker: ClientSession, args: dict,
) -> types.CallToolResult:
    """Capture and save a screenshot as a uint8 array in RGB order."""
    handler = (
        "EMCP_WB_RAW_ScreenShot" if args.get("raw")
        else "EMCP_WB_Basic_ScreenShot"
    )
    path = args["path"]
    if not path.strip():
        return text_result("A screenshot path is required.", error=True)
    output = Path(path)
    if output.suffix.lower() != ".npy":
        return text_result("The output path must end in .npy.", error=True)

    try:
        output = output.absolute()
        output.parent.mkdir(parents=True, exist_ok=True)
        local_app_data = os.environ.get("LOCALAPPDATA")
        capture_root = (
            Path(local_app_data) / "Temp" if local_app_data else None
        )
        if capture_root is not None:
            capture_root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="wbvision-", dir=capture_root) as tmp:
            capture = Path(tmp) / "capture"
            reply = await call_workbench(
                worker, handler,
                {"path": capture.as_posix()},
            )
            if failure := reply.failure("Error capturing screenshot: "):
                return failure

            data = reply.data or {}
            if data.get("status") != "ok" and data.get("success") is not True:
                detail = data.get("message") or "Capture was not confirmed."
                return text_result(detail + reply.footer, error=True)

            try:
                source, pixels, image_format = await _wait_for_capture(capture)
            except TimeoutError as exc:
                return text_result(
                    f"Error reading Workbench capture: {exc}"
                    + reply.footer, error=True,
                )
            await anyio.to_thread.run_sync(
                _save_capture, source, pixels, image_format, output
            )

    except (OSError, ValueError) as exc:
        return text_result(f"Error saving screenshot array: {exc}", error=True)

    bitmap_output = output.with_suffix(".bmp")
    return reply.result(
        f"Screenshot saved: {output}\nBitmap saved: {bitmap_output}"
    )
