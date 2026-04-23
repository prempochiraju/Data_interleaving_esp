# Paper Alignment Notes

This note compares the implementation in this repository against the PDF:

- [Data_Interleaving_for_Congestion_Reduction_in_Mobile_Traffic_Transmission.pdf](/C:/Users/pyppr/projects/Data_Interleaving/docs/Data_Interleaving_for_Congestion_Reduction_in_Mobile_Traffic_Transmission.pdf)

## Procedure extracted from the paper

From Section IV of the paper, the DITMC procedure is described as follows:

1. Voice samples are received or generated.
2. A decision is made on accumulated samples `n`.
3. Samples are checked for silence bytes or voice bytes.
4. Silence bytes are checked for continuous repetition of more than three bytes.
5. If repetition reaches four or more bytes and `BATTERY OFF` was not sent before, transmit `BATTERY OFF` and put transmission power in DOWN mode.
6. If repetition continues while `BATTERY OFF` is already active, the repeated sample/byte is dropped.
7. If repetition ends while `BATTERY OFF` is active, switch transmission power UP, send `BATTERY ON`, and resume normal voice transmission.
8. The paper states that `BATTERY OFF` is transmitted after the first voice byte when repetition is four or more.

## What is now faithful

- The default DITMC path in `src/data_interleaving/analysis.py` is byte-oriented rather than frame-energy-based.
- It detects runs of repeated bytes and also treats silence bytes as a redundant run category.
- It accounts for one `BATTERY OFF` code and one `BATTERY ON` code per interleaving segment.
- It suppresses repeated bytes after entering an interleaving segment.
- It reports the same top-level metrics emphasized by the paper: total bytes, interleaved bytes, overhead bytes, and segment count.

## What the old code did differently

- The previous `DITMC_Python_Implementation.py` quantized samples before comparing them, which is not stated in the paper.
- The previous implementation counted interleaving only after the threshold byte/sample had already been reached, which is stricter than the paper phrase "after the first voice byte."
- `Smart_DITMC_v2.py` uses frame energy and adaptive thresholds. The paper explicitly says DITMC does not use voice detectors, so this script is better treated as an extension rather than the base method.

## Remaining assumptions

- The paper does not fully formalize the byte-buffering logic, so the implementation uses an offline accounting rule: if a run reaches length 4 or more, all but the first byte in that run are considered interleavable.
- For WAV PCM data, silence bytes are assumed to be:
  - `128` for 8-bit unsigned PCM
  - `0` for 16-bit PCM bytes
- The paper refers to accumulated `n` samples but does not define `n` precisely in the extracted text. The current implementation models a continuous byte stream instead of exposing `n` as a separate control parameter.
- The Erlang and blocking-probability parts of the paper are still documented but not implemented in the current codebase. The code focuses on the byte-level interleaving mechanism.

## Practical interpretation

The repository now distinguishes two modes clearly:

- `paper_ditmc`: closer to the PDF's described byte-level DITMC behavior
- `smart_ditmc`: an experimental extension retained from the original folder for comparison
