"""Find the moments a video's picture changes a lot, frame by frame.

Front end: decodes every frame with ffmpeg, hands it to the core in
vision_engine.py, then reports each change with timestamps, scores, the
screen regions that changed, and before/after frames.
"""

import argparse
import base64
import csv
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np
from mcp import types

from ..results import text_result
from .video_frames import _tool, extract_frames, probe
from .vision_engine import (
    ChangeEvent,
    ChangeTimeline,
    FrameChange,
    find_big_changes,
)

_PTS = re.compile(r"pts_time:\s*(-?[\d.]+(?:e[-+]?\d+)?)")


def clock(seconds: float) -> str:
    """12.3456 -> 00:00:12.346"""
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def analyze(
    video: Path, *, start: float, end: float | None, width: int,
    span_seconds: float, meta: dict,
) -> tuple[ChangeTimeline, int]:
    """Decode every frame small and gray; return the filled timeline."""
    height = max(2, round(meta["height"] * width / meta["width"] / 2) * 2)
    fps = float(Fraction(meta["fps"] or "30")) or 30.0
    span = max(1, round(span_seconds * fps))
    cmd = [_tool("ffmpeg"), "-hide_banner", "-nostats", "-loglevel", "info",
           "-copyts", "-ss", f"{start}"]
    if end is not None:
        cmd += ["-to", f"{end}"]
    cmd += ["-i", str(video), "-an", "-fps_mode", "passthrough",
            "-vf", f"scale={width}:{height},format=gray,showinfo",
            "-f", "rawvideo", "-"]

    timeline = ChangeTimeline(span)
    size = width * height
    # stderr goes to a file so a full pipe cannot stall the frame reader.
    with tempfile.TemporaryFile("w+", encoding="utf-8",
                                errors="replace") as log, subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=log) as proc:
        assert proc.stdout is not None
        while (buf := proc.stdout.read(size)) and len(buf) == size:
            # Times are filled in after decoding, from showinfo's full log.
            timeline.add(np.frombuffer(buf, np.uint8).reshape(height, width), 0.0)
        proc.stdout.close()
        if proc.wait() != 0:
            log.seek(0)
            raise RuntimeError(f"ffmpeg failed: {log.read()[-2000:].strip()}")
        log.seek(0)
        times = [float(t) for t in _PTS.findall(log.read())]
    if len(times) == len(timeline.frames):
        for f, t in zip(timeline.frames, times):
            f.time = t
    else:
        # shortcut: constant-rate fallback if showinfo output is unreadable.
        for f in timeline.frames:
            f.time = start + f.index / fps
    return timeline, span


def write_timeline(path: Path, frames: list[FrameChange]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow([
            "frame", "time_s", "clock", "score", "changed_ratio",
            "hist_dist", "pixel_diff", "span_score",
        ])
        for f in frames:
            out.writerow([
                f.index, f"{f.time:.6f}", clock(f.time), f"{f.step.score:.4f}",
                f"{f.step.changed_ratio:.4f}", f"{f.step.hist_dist:.4f}",
                f"{f.step.pixel_diff:.4f}", f"{f.span.score:.4f}",
            ])


def describe(n: int, e: ChangeEvent) -> list[str]:
    head = (f"#{n} {e.kind.upper():8s} {clock(e.peak_time)} "
            f"({e.peak_time:.3f}s, frame {e.peak_index})  "
            f"score {e.score:.3f} / threshold {e.threshold:.3f}")
    if e.kind == "cut":
        span = (f"   between frame {e.start_index} @ {e.start_time:.3f}s "
                f"and frame {e.end_index} @ {e.end_time:.3f}s "
                f"({(e.end_time - e.start_time) * 1000:.1f} ms)")
    else:
        span = (f"   from {clock(e.start_time)} to {clock(e.end_time)} "
                f"({e.end_time - e.start_time:.3f}s, frames "
                f"{e.start_index}-{e.end_index}); fastest at "
                f"{e.peak_time:.3f}s")
    d = e.diff
    detail = (f"   changed area {d.changed_ratio:.0%}, tone shift "
              f"{d.hist_dist:.2f}, mean pixel change {d.pixel_diff:.0%}")
    where = "   where: " + (", ".join(e.regions) or "small/scattered area")
    return [head, span, detail, where]


def image_big_change(args: dict) -> types.CallToolResult:
    """MCP handler: report every big picture change in a video."""
    video = Path(args["path"]).expanduser().absolute()
    if not video.is_file():
        return text_result(f"Video not found: {video}", error=True)
    start = max(0.0, float(args.get("start", 0)))
    end = args.get("end")
    max_events = int(args.get("max_events", 20))
    inline = args.get("inline", True)
    output_dir = Path(
        args.get("output_dir") or video.with_name(video.stem + "_changes")
    ).absolute()

    try:
        meta = probe(video)
        if end is not None and float(end) <= start:
            return text_result(f"Empty range {start}-{end}s.", error=True)
        timeline, span = analyze(
            video, start=start, end=None if end is None else float(end),
            width=int(args.get("analysis_width", 160)),
            span_seconds=float(args.get("span_seconds", 0.5)), meta=meta,
        )
        frames = timeline.frames
        if len(frames) < 2:
            return text_result("Fewer than 2 frames decoded.", error=True)
        events = find_big_changes(
            frames, span,
            sensitivity=float(args.get("sensitivity", 4.0)),
            min_score=float(args.get("min_score", 0.2)),
            min_gap=float(args.get("min_gap", 0.25)),
        )
        if len(events) > max_events:
            keep = sorted(events, key=lambda e: -e.score)[:max_events]
            events = sorted(keep, key=lambda e: e.peak_time)
        output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = output_dir / "timeline.csv"
        write_timeline(csv_path, frames)
        shots = [
            extract_frames(
                video, output_dir / f"change_{n:02d}",
                [e.start_time, e.end_time] if e.kind == "gradual"
                else [e.start_time, e.peak_time],
                int(args.get("width", 640)),
            )
            for n, e in enumerate(events, 1)
        ]
    except subprocess.CalledProcessError as exc:
        return text_result(f"ffmpeg failed: {exc.stderr.strip()}", error=True)
    except (OSError, ValueError, RuntimeError,
            subprocess.TimeoutExpired) as exc:
        return text_result(f"Error analyzing video: {exc}", error=True)

    lines = [
        f"Video: {video}",
        f"Analyzed {len(frames)} frames, {clock(frames[0].time)} - "
        f"{clock(frames[-1].time)} ({meta['fps']} fps, "
        f"gradual window {span} frames).",
        f"Big changes found: {len(events)}",
        "",
    ]
    content: list = []
    for n, (e, shot) in enumerate(zip(events, shots), 1):
        lines += describe(n, e)
        lines += [f"   {label}: {path}" for label, (_, path)
                  in zip(("before", "after"), shot)]
        lines.append("")
        if inline:
            for label, (t, path) in zip(("before", "after"), shot):
                content.append(types.TextContent(
                    type="text", text=f"#{n} {label} {clock(t)}"))
                content.append(types.ImageContent(
                    type="image", mimeType="image/jpeg",
                    data=base64.b64encode(path.read_bytes()).decode("ascii"),
                ))
    lines.append(f"Per-frame scores: {csv_path}")
    content.insert(0, types.TextContent(type="text", text="\n".join(lines)))
    return types.CallToolResult(content=content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Video file (mp4, mkv, ...)")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float)
    parser.add_argument("--sensitivity", type=float, default=4.0)
    parser.add_argument("--min-score", type=float, default=0.2)
    parser.add_argument("--max-events", type=int, default=20)
    parser.add_argument("--output-dir")
    ns = parser.parse_args()
    result = image_big_change({
        "path": ns.path, "start": ns.start, "end": ns.end,
        "sensitivity": ns.sensitivity, "min_score": ns.min_score,
        "max_events": ns.max_events, "output_dir": ns.output_dir,
        "inline": False,
    })
    summary = result.content[0]
    assert isinstance(summary, types.TextContent)
    print(summary.text)
    raise SystemExit(1 if result.isError else 0)


if __name__ == "__main__":
    main()
