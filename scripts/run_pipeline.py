from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from data_interleaving import run_pipeline


def main() -> int:
    records = run_pipeline(PROJECT_ROOT)
    print(f"Processed {len(records)} WAV file(s).")
    print(f"Input folder: {PROJECT_ROOT / 'input_samples' / 'converted_wav'}")
    print(f"Per-file outputs: {PROJECT_ROOT / 'output' / 'analysis'}")
    print(f"Summary results: {PROJECT_ROOT / 'results'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
