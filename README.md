# Data Interleaving for Congestion Reduction in Mobile Traffic Transmission

This repository is a cleaned working area for a paper/project on Data Interleaving Technique in Mobile Communication (DITMC). It keeps the original research assets safe, organizes the sample inputs, and provides a simple Python pipeline for analyzing prepared WAV files with a paper-oriented DITMC implementation plus one explicit experimental extension.

## Project layout

```text
Data_Interleaving/
|-- README.md
|-- requirements.txt
|-- esp32_hardware/
|   |-- platformio.ini
|   `-- ditmc_node/
|-- docs/
|-- notes/
|-- src/
|   `-- data_interleaving/
|-- scripts/
|   `-- run_pipeline.py
|-- tests/
|-- input_samples/
|   |-- converted_wav/
|   `-- raw_wma/
|-- output/
|   `-- analysis/
|-- results/
|-- archive/
|   |-- legacy_root/
|   |-- notebook_checkpoints/
|   `-- source_archives/
```

## What is in this project

- `archive/legacy_root/` keeps the original top-level Python scripts unchanged for reference.
- `input_samples/raw_wma/` holds the original sample audio files.
- `input_samples/converted_wav/` holds the prepared WAV files that the starter analysis pipeline uses.
- `src/data_interleaving/` contains the cleaned reusable Python code.
- `esp32_hardware/` contains an ESP32 Arduino/PlatformIO firmware for practical hardware tests over ESP-NOW.
- `output/analysis/` stores per-file JSON outputs.
- `results/` stores run summaries in CSV and JSON form.
- `docs/paper_alignment.md` explains what the PDF specifies, what the code implements faithfully, and what remains assumed or extended.

## How to run

1. Create and activate a virtual environment if you want isolation.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Run the pipeline from the project root:

```bash
python scripts/run_pipeline.py
```

## Inputs and outputs

- Put raw sample inputs in `input_samples/raw_wma/`.
- Put WAV files that are ready for analysis in `input_samples/converted_wav/`.
- Per-file analysis outputs are written to `output/analysis/`.
- Aggregated run results are written to `results/run_summary.csv` and `results/latest_run.json`.

## Notes

- The default DITMC implementation now follows the paper more closely by operating on PCM voice bytes, looking for runs of 4 or more repeated or silent bytes, and accounting for `BATTERY OFF` / `BATTERY ON` overhead.
- The `smart_ditmc` result is kept as an explicit extension from the older script. It is not the paper's original procedure.
- The starter pipeline currently analyzes WAV files with the built-in `wave` module, so `.wma` files are preserved as source material but are not decoded automatically.
- If you later add a conversion step from WMA to WAV, `input_samples/raw_wma/` is the right place to source those files from.

## ESP32 hardware test

The `esp32_hardware/` folder lets you test the DITMC byte interleaving on real ESP32 boards. Flash the same sketch to each ESP32, set one board as `receiver`, and set the two laptop-connected boards as `sender` over Serial Monitor.

Quick receiver setup:

```text
role receiver
start
mac
```

Quick sender setup:

```text
role sender
peer AA:BB:CC:DD:EE:FF
sample mixed
interval 1000
start
```

Replace `AA:BB:CC:DD:EE:FF` with the receiver MAC printed by the receiver board. See `esp32_hardware/README.md` for the full test procedure and command list.
