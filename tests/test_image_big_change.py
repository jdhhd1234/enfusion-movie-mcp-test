"""Big-change detection: core on synthetic arrays, front end with ffmpeg."""

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from mcp import types

from src.tools.python.vision.image_big_change import clock, image_big_change
from src.tools.python.vision.vision_engine import (
    ChangeTimeline,
    find_big_changes,
)

FPS = 30


def run(frames: list[np.ndarray], span: int = 15):
    timeline = ChangeTimeline(span)
    for i, frame in enumerate(frames):
        timeline.add(frame, i / FPS)
    return find_big_changes(timeline.frames, span)


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(0)

    def noisy(self, value: int) -> np.ndarray:
        base = np.full((90, 160), value, np.int16)
        noise = self.rng.integers(-3, 4, base.shape)
        return np.clip(base + noise, 0, 255).astype(np.uint8)

    def test_static_noise_has_no_events(self):
        self.assertEqual(run([self.noisy(100) for _ in range(90)]), [])

    def test_cut_is_found_at_exact_frame(self):
        frames = [self.noisy(40) for _ in range(45)]
        frames += [self.noisy(200) for _ in range(45)]
        [event] = run(frames)
        self.assertEqual((event.kind, event.peak_index), ("cut", 45))
        self.assertEqual(event.regions, ["whole frame"])

    def test_local_change_names_its_region(self):
        frames = [self.noisy(40) for _ in range(60)]
        for frame in frames[30:]:
            frame[:30, :53] = 230  # top-left cell only
        [event] = run(frames)
        self.assertEqual(event.peak_index, 30)
        self.assertEqual(event.regions, ["top-left"])

    def test_fade_is_gradual_not_cut(self):
        frames = [self.noisy(30) for _ in range(30)]
        frames += [self.noisy(30 + 3 * i) for i in range(60)]  # 2 s fade
        frames += [self.noisy(210) for _ in range(30)]
        [event] = run(frames)
        self.assertEqual(event.kind, "gradual")
        self.assertLess(event.start_index, 45)
        self.assertGreater(event.end_index, 75)

    def test_clock(self):
        self.assertEqual(clock(3723.4567), "01:02:03.457")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "ffmpeg not installed")
class FrontEndTest(unittest.TestCase):
    def test_cut_in_video(self):
        with TemporaryDirectory() as tmp:
            video = Path(tmp) / "cut.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error",
                 "-f", "lavfi", "-i", "color=blue:s=320x240:r=30:d=2",
                 "-f", "lavfi", "-i", "color=red:s=320x240:r=30:d=2",
                 "-filter_complex", "[0][1]concat=n=2:v=1,format=yuv420p",
                 str(video)],
                check=True,
            )
            result = image_big_change({"path": str(video)})
            text = result.content[0]
            assert isinstance(text, types.TextContent)
            self.assertFalse(result.isError, text.text)
            self.assertIn("Big changes found: 1", text.text)
            self.assertIn("CUT      00:00:02.000", text.text)
            images = [c for c in result.content
                      if isinstance(c, types.ImageContent)]
            self.assertEqual(len(images), 2)
            self.assertTrue((Path(tmp) / "cut_changes" / "timeline.csv")
                            .is_file())


if __name__ == "__main__":
    unittest.main()
