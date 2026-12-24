"""Sample frames from a video with ffmpeg so an AI client can look at them."""

import argparse
import base64
import json
import shutil
import subprocess
from pathlib import Path

from mcp import types

from ..results import text_result

MAX_FRAMES = 64


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(
            f"{name} not found on PATH. Install FFmpeg "
            "(e.g. `winget install Gyan.FFmpeg`) and restart the MCP server."
        )
    return path


def probe(video: Path) -> dict:
    """Return duration and the first video stream's codec, size and rate."""
    out = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-print_format", "json",
         "-show_entries",
         "format=duration:stream=codec_type,codec_name,width,height,"
         "avg_frame_rate",
         str(video)],
        capture_output=True, text=True, check=True, timeout=60,
    )
    info = json.loads(out.stdout)
    stream = next(
        (s for s in info.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    if stream is None:
        raise ValueError(f"No video stream in {video}.")
    return {
        "duration": float(info.get("format", {}).get("duration") or 0),
        "codec": stream.get("codec_name"),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": stream.get("avg_frame_rate"),
        "has_audio": any(
            s.get("codec_type") == "audio" for s in info.get("streams", [])
        ),
    }


def sample_times(start: float, end: float, count: int) -> list[float]:
    """Centres of `count` equal slices of [start, end], so no frame sits on EOF."""
    step = (end - start) / count
    return [round(start + step * (i + 0.5), 3) for i in range(count)]


def extract_frames(
    video: Path, output_dir: Path, times: list[float], width: int,
) -> list[tuple[float, Path]]:
    ffmpeg = _tool("ffmpeg")
    output_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for index, t in enumerate(times, 1):
        frame = output_dir / f"frame_{index:03d}_{t:09.3f}s.jpg"
        # -ss before -i seeks by keyframe then decodes forward: fast and exact.
        subprocess.run(
            [ffmpeg, "-v", "error", "-y", "-ss", f"{t}", "-i", str(video),
             "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2",
             "-q:v", "3", str(frame)],
            capture_output=True, text=True, check=True, timeout=120,
        )
        if frame.is_file():
            frames.append((t, frame))
    return frames


def video_frames(args: dict) -> types.CallToolResult:
    """MCP handler: probe the video, save sampled JPEG frames, return them."""
    video = Path(args["path"]).expanduser().absolute()
    if not video.is_file():
        return text_result(f"Video not found: {video}", error=True)
    count = min(int(args.get("max_frames", 12)), MAX_FRAMES)
    width = int(args.get("width", 768))
    inline = args.get("inline", True)
    output_dir = Path(
        args.get("output_dir") or video.with_name(video.stem + "_frames")
    ).absolute()

    try:
        meta = probe(video)
        start = max(0.0, float(args.get("start", 0)))
        end = float(args.get("end") or meta["duration"])
        end = min(end, meta["duration"]) if meta["duration"] else end
        if end <= start:
            return text_result(
                f"Empty range {start}-{end}s (duration {meta['duration']}s).",
                error=True,
            )
        frames = extract_frames(
            video, output_dir, sample_times(start, end, count), width
        )
    except subprocess.CalledProcessError as exc:
        return text_result(f"ffmpeg failed: {exc.stderr.strip()}", error=True)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return text_result(f"Error reading video: {exc}", error=True)
    if not frames:
        return text_result("ffmpeg produced no frames.", error=True)

    lines = [
        f"Video: {video}",
        f"Duration {meta['duration']:.3f}s, {meta['width']}x{meta['height']}, "
        f"{meta['codec']}, fps {meta['fps']}, audio: {meta['has_audio']}",
        f"Sampled {len(frames)} frames from {start:.3f}s to {end:.3f}s "
        f"into {output_dir}:",
        *(f"  t={t:.3f}s  {path}" for t, path in frames),
    ]
    content: list = [types.TextContent(type="text", text="\n".join(lines))]
    if inline:
        for t, path in frames:
            content.append(types.TextContent(type="text", text=f"t={t:.3f}s"))
            content.append(types.ImageContent(
                type="image", mimeType="image/jpeg",
                data=base64.b64encode(path.read_bytes()).decode("ascii"),
            ))
    return types.CallToolResult(content=content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Video file (mp4, mkv, ...)")
    parser.add_argument("--max-frames", type=int, default=12)
    parser.add_argument("--width", type=int, default=768)
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float)
    parser.add_argument("--output-dir")
    ns = parser.parse_args()
    result = video_frames({
        "path": ns.path, "max_frames": ns.max_frames, "width": ns.width,
        "start": ns.start, "end": ns.end, "output_dir": ns.output_dir,
        "inline": False,
    })
    summary = result.content[0]
    assert isinstance(summary, types.TextContent)
    print(summary.text)
    raise SystemExit(1 if result.isError else 0)


if __name__ == "__main__":
    main()
