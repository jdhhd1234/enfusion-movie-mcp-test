"""video_frames: sampling math always; extraction only when ffmpeg is installed."""

import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import types

from src.tools.python.vision.video_frames import sample_times, video_frames


class VideoFramesTest(unittest.TestCase):
    def test_sample_times_are_slice_centres(self):
        self.assertEqual(sample_times(0, 10, 4), [1.25, 3.75, 6.25, 8.75])

    def test_missing_video_is_error(self):
        result = video_frames({"path": "does/not/exist.mp4"})
        self.assertTrue(result.isError)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "ffmpeg not installed")
    def test_extracts_inline_frames(self):
        with TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc=duration=3:size=320x240:rate=10",
                 "-pix_fmt", "yuv420p", str(video)],
                check=True,
            )
            result = video_frames({"path": str(video), "max_frames": 3})
            self.assertFalse(result.isError, result.content[0])
            images = [c for c in result.content
                      if isinstance(c, types.ImageContent)]
            self.assertEqual(len(images), 3)
            self.assertEqual(
                len(list((Path(tmp) / "clip_frames").glob("*.jpg"))), 3
            )


if __name__ == "__main__":
    unittest.main()
