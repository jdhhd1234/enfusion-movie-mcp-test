"""Draw Canny edges and corners from an RGB screenshot array.

Also holds the frame-change core used by image_big_change.py.
"""

import argparse
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


# ---------------------------------------------------------------------------
# Big-change detection over a sequence of grayscale frames
# ---------------------------------------------------------------------------

GRID = 3
CELL_NAMES = (
    "top-left", "top", "top-right",
    "left", "center", "right",
    "bottom-left", "bottom", "bottom-right",
)
_HIST_KERNEL = np.array([1, 4, 6, 4, 1], dtype=np.float32) / 16


@dataclass
class FrameDiff:
    """How much one frame differs from another, every value in 0..1."""

    score: float
    pixel_diff: float
    hist_dist: float
    changed_ratio: float
    cells: list[float]


@dataclass
class FrameChange:
    """Change of frame `index` against the previous frame and `span` back."""

    index: int
    time: float
    step: FrameDiff
    span: FrameDiff


@dataclass
class ChangeEvent:
    """A moment where the picture changed a lot."""

    kind: str  # "cut": within one frame; "gradual": fade, pan, slow wipe
    start_index: int
    end_index: int
    peak_index: int
    start_time: float
    end_time: float
    peak_time: float
    score: float
    threshold: float
    diff: FrameDiff
    regions: list[str] = field(default_factory=list)


def _histogram(gray: np.ndarray) -> np.ndarray:
    hist = cv2.calcHist([gray], [0], None, [32], [0, 256]).ravel()
    # Smoothing keeps a small brightness shift from reading as a new picture.
    hist = np.convolve(hist, _HIST_KERNEL, mode="same")
    return (hist / max(hist.sum(), 1)).astype(np.float32)


def compare_frames(
    before: np.ndarray, after: np.ndarray, pixel_threshold: int = 25,
) -> FrameDiff:
    """Compare two blurred grayscale frames of the same size."""
    diff = cv2.absdiff(before, after)
    mask = diff > pixel_threshold
    pixel_diff = float(diff.mean()) / 255
    hist_dist = float(cv2.compareHist(
        _histogram(before), _histogram(after), cv2.HISTCMP_BHATTACHARYYA
    ))
    changed_ratio = float(mask.mean())
    h, w = mask.shape
    cells = [
        float(mask[r * h // GRID:(r + 1) * h // GRID,
                   c * w // GRID:(c + 1) * w // GRID].mean())
        for r in range(GRID) for c in range(GRID)
    ]
    # Mean of three views: area changed, tone distribution, average strength.
    score = (changed_ratio + hist_dist + min(1.0, 4 * pixel_diff)) / 3
    return FrameDiff(score, pixel_diff, hist_dist, changed_ratio, cells)


class ChangeTimeline:
    """Feed frames in order; keeps per-frame change metrics, not the frames."""

    def __init__(self, span: int = 15) -> None:
        self.span = max(1, span)
        self.frames: list[FrameChange] = []
        self._recent: deque[np.ndarray] = deque(maxlen=self.span + 1)

    def add(self, gray: np.ndarray, time: float) -> FrameChange:
        frame = cv2.GaussianBlur(gray, (3, 3), 0)
        if self._recent:
            step = compare_frames(self._recent[-1], frame)
            span = compare_frames(self._recent[0], frame)
        else:
            step = span = FrameDiff(0.0, 0.0, 0.0, 0.0, [0.0] * GRID * GRID)
        self._recent.append(frame)
        change = FrameChange(len(self.frames), time, step, span)
        self.frames.append(change)
        return change


def adaptive_threshold(
    scores: np.ndarray, sensitivity: float, min_score: float,
    max_score: float = 0.5,
) -> float:
    """Median + sensitivity * robust sigma, clamped to [min_score, max_score].

    The ceiling keeps a clip that is mostly change (a short range around a
    fade, a rapid montage) from raising the bar above its own changes.
    """
    if scores.size == 0:
        return min_score
    median = float(np.median(scores))
    mad = float(np.median(np.abs(scores - median))) * 1.4826
    return min(max(min_score, median + sensitivity * mad),
               max(min_score, max_score))


def changed_regions(cells: list[float], ratio: float = 0.3) -> list[str]:
    names = [n for n, v in zip(CELL_NAMES, cells) if v >= ratio]
    return ["whole frame"] if len(names) == len(CELL_NAMES) else names


def find_big_changes(
    frames: list[FrameChange],
    span: int,
    sensitivity: float = 4.0,
    min_score: float = 0.2,
    min_gap: float = 0.25,
) -> list[ChangeEvent]:
    """Find cuts (one-frame jumps) and gradual changes, in time order."""
    if len(frames) < 2:
        return []
    steps = np.array([f.step.score for f in frames[1:]])
    spans = np.array([f.span.score for f in frames[span:]])
    step_thr = adaptive_threshold(steps, sensitivity, min_score)
    span_thr = adaptive_threshold(spans, sensitivity, min_score)

    cuts: list[ChangeEvent] = []
    for f in sorted(frames[1:], key=lambda f: -f.step.score):
        if f.step.score < step_thr:
            break
        if any(abs(f.time - c.peak_time) < min_gap for c in cuts):
            continue
        prev = frames[f.index - 1]
        cuts.append(ChangeEvent(
            "cut", prev.index, f.index, f.index, prev.time, f.time, f.time,
            f.step.score, step_thr, f.step, changed_regions(f.step.cells),
        ))

    # A cut also lifts the span score for `span` frames after it.
    near_cut = {
        i for c in cuts for i in range(c.peak_index, c.peak_index + span + 1)
    }
    gradual: list[ChangeEvent] = []
    run: list[FrameChange] = []
    for f in frames[span:] + [None]:
        if f is not None and f.span.score >= span_thr and f.index not in near_cut:
            run.append(f)
            continue
        if run:
            # The span window lags the change by about half its length.
            first = frames[max(0, run[0].index - span // 2 - 1)]
            last = frames[max(first.index, run[-1].index - span // 2)]
            top = max(run, key=lambda r: r.span.score)
            fast = max(frames[first.index:last.index + 1],
                       key=lambda r: r.step.score)
            gradual.append(ChangeEvent(
                "gradual", first.index, last.index, fast.index,
                first.time, last.time, fast.time,
                top.span.score, span_thr, top.span,
                changed_regions(top.span.cells),
            ))
            run = []
    return sorted(cuts + gradual, key=lambda e: e.peak_time)


def open_npy_file(npy_path: str | Path) -> np.ndarray:
    """Load a Workbench screenshot saved as an RGB array."""
    return np.load(npy_path, allow_pickle=False)


class VisionEngine:
    """Detect features and render them for one RGB screenshot."""

    def __init__(self, image: np.ndarray) -> None:
        self._gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)

    def detect_corners(
        self,
        max_corners: int = 2500,
        quality_level: float = 0.01,
        min_distance: int = 3,
    ) -> np.ndarray:
        """Return Shi–Tomasi corner coordinates in (x, y) order."""
        corners = cv2.goodFeaturesToTrack(
            self._gray, max_corners, quality_level, min_distance
        )
        if corners is None:
            return np.empty((0, 2), dtype=np.int32)
        return np.rint(corners.reshape(-1, 2)).astype(np.int32)

    def detect_canny_edges(
        self,
        low_threshold: int = 50,
        high_threshold: int = 150,
    ) -> np.ndarray:
        """Return a binary edge image after reducing local noise."""
        blurred = cv2.GaussianBlur(self._gray, (5, 5), 0)
        return cv2.Canny(blurred, low_threshold, high_threshold)

    def render_hybrid(self, corners: np.ndarray) -> np.ndarray:
        """Draw gray edges with white corner markers."""
        canvas = self.detect_canny_edges() // 2
        for x, y in corners.tolist():
            cv2.circle(canvas, (x, y), radius=2, color=255, thickness=-1)
        return canvas


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="RGB screenshot .npy file")
    parser.add_argument("output", type=Path, help="Output image path")
    args = parser.parse_args()

    engine = VisionEngine(open_npy_file(args.input))
    corners = engine.detect_corners()
    Image.fromarray(engine.render_hybrid(corners)).save(args.output)
    print(corners.tolist())


if __name__ == "__main__":
    main()