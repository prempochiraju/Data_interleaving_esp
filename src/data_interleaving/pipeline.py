from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .analysis import load_wav_mono, simulate_ditmc, simulate_smart_ditmc


@dataclass
class PipelinePaths:
    project_root: Path
    converted_input_dir: Path
    raw_input_dir: Path
    output_dir: Path
    analysis_dir: Path
    results_dir: Path


def default_paths(project_root: Path | None = None) -> PipelinePaths:
    root = project_root or Path(__file__).resolve().parents[2]
    return PipelinePaths(
        project_root=root,
        converted_input_dir=root / "input_samples" / "converted_wav",
        raw_input_dir=root / "input_samples" / "raw_wma",
        output_dir=root / "output",
        analysis_dir=root / "output" / "analysis",
        results_dir=root / "results",
    )


def ensure_directories(paths: PipelinePaths) -> None:
    for directory in (paths.output_dir, paths.analysis_dir, paths.results_dir):
        directory.mkdir(parents=True, exist_ok=True)


def analyze_wav_file(wav_path: Path) -> dict[str, object]:
    samples, sample_width, sample_rate = load_wav_mono(wav_path)
    paper_ditmc = simulate_ditmc(samples, sample_width)
    smart = simulate_smart_ditmc(samples, sample_width, sample_rate)

    return {
        "file_name": wav_path.name,
        "source_path": str(wav_path),
        "sample_rate_hz": sample_rate,
        "sample_width_bytes": sample_width,
        "sample_count": int(samples.size),
        "paper_ditmc": paper_ditmc.to_dict(),
        "smart_ditmc": smart.to_dict(),
    }


def write_file_output(record: dict[str, object], analysis_dir: Path) -> None:
    output_path = analysis_dir / f"{Path(str(record['file_name'])).stem}.json"
    output_path.write_text(json.dumps(record, indent=2), encoding="utf-8")


def write_summary(records: list[dict[str, object]], results_dir: Path) -> None:
    timestamp = datetime.now(timezone.utc).isoformat()
    summary_path = results_dir / "run_summary.csv"
    json_path = results_dir / "latest_run.json"

    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "file_name",
                "sample_rate_hz",
                "sample_width_bytes",
                "sample_count",
                "paper_ditmc_interleaving_percent",
                "paper_ditmc_overhead_percent",
                "smart_interleaving_percent",
                "smart_overhead_percent",
                "smart_enhanced_utilization_percent",
            ],
        )
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "file_name": record["file_name"],
                    "sample_rate_hz": record["sample_rate_hz"],
                    "sample_width_bytes": record["sample_width_bytes"],
                    "sample_count": record["sample_count"],
                    "paper_ditmc_interleaving_percent": record["paper_ditmc"]["interleaving_percent"],
                    "paper_ditmc_overhead_percent": record["paper_ditmc"]["overhead_percent"],
                    "smart_interleaving_percent": record["smart_ditmc"]["interleaving_percent"],
                    "smart_overhead_percent": record["smart_ditmc"]["overhead_percent"],
                    "smart_enhanced_utilization_percent": record["smart_ditmc"]["enhanced_utilization_percent"],
                }
            )

    payload = {
        "generated_at_utc": timestamp,
        "file_count": len(records),
        "records": records,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def run_pipeline(project_root: Path | None = None) -> list[dict[str, object]]:
    """Analyze all prepared WAV files and write per-file plus aggregate outputs."""
    paths = default_paths(project_root)
    ensure_directories(paths)

    if not paths.converted_input_dir.exists():
        raise FileNotFoundError(f"Converted WAV input folder not found: {paths.converted_input_dir}")

    wav_files = sorted(paths.converted_input_dir.rglob("*.wav"))
    records: list[dict[str, object]] = []

    for wav_file in wav_files:
        record = analyze_wav_file(wav_file)
        write_file_output(record, paths.analysis_dir)
        records.append(record)

    write_summary(records, paths.results_dir)
    return records
