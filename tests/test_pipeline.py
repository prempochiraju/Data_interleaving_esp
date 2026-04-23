from __future__ import annotations

import json
import shutil
import struct
import sys
import unittest
import wave
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from data_interleaving.pipeline import run_pipeline
from data_interleaving.analysis import simulate_paper_ditmc_bytes


def create_test_wav(path: Path) -> None:
    """Create a tiny mono WAV file with repeated samples for a deterministic test."""
    samples = [0] * 80 + [1000] * 80 + [0] * 80
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(8000)
        wav_file.writeframes(b"".join(struct.pack("<h", value) for value in samples))


class PipelineTestCase(unittest.TestCase):
    def test_paper_ditmc_interleaves_after_four_repeated_bytes(self) -> None:
        stats = simulate_paper_ditmc_bytes(bytes([7, 7, 7, 7]))
        self.assertEqual(stats.total_voice_bytes, 4)
        self.assertEqual(stats.interleaved_bytes, 3)
        self.assertEqual(stats.overhead_bytes, 4)
        self.assertEqual(stats.num_segments, 1)

    def test_paper_ditmc_ignores_short_runs(self) -> None:
        stats = simulate_paper_ditmc_bytes(bytes([5, 5, 5]))
        self.assertEqual(stats.interleaved_bytes, 0)
        self.assertEqual(stats.overhead_bytes, 0)
        self.assertEqual(stats.num_segments, 0)

    def test_pipeline_writes_outputs(self) -> None:
        tmp_path = PROJECT_ROOT / "tests" / "_tmp_pipeline"
        if tmp_path.exists():
            shutil.rmtree(tmp_path)

        try:
            (tmp_path / "input_samples" / "converted_wav").mkdir(parents=True)
            (tmp_path / "input_samples" / "raw_wma").mkdir(parents=True)

            wav_path = tmp_path / "input_samples" / "converted_wav" / "sample.wav"
            create_test_wav(wav_path)

            records = run_pipeline(tmp_path)

            self.assertEqual(len(records), 1)
            self.assertTrue((tmp_path / "output" / "analysis" / "sample.json").exists())
            self.assertTrue((tmp_path / "results" / "run_summary.csv").exists())
            self.assertTrue((tmp_path / "results" / "latest_run.json").exists())

            payload = json.loads((tmp_path / "results" / "latest_run.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["file_count"], 1)
            self.assertIn("paper_ditmc", payload["records"][0])
            self.assertIn("smart_ditmc", payload["records"][0])
        finally:
            if tmp_path.exists():
                shutil.rmtree(tmp_path)


if __name__ == "__main__":
    unittest.main()
