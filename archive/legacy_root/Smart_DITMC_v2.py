
"""
Smart_DITMC_v2.py

"Smart" DITMC implementation inspired by Hemant Purohit's
Data Interleaving Technique in Mobile Communication (DITMC),
extended with simple signal analysis instead of strict exact-sample
repetition.

Key ideas:
- Work on short frames (e.g., 10 ms)
- Compute per-frame energy
- Classify frames as low-information (silence / very low energy)
  using an adaptive threshold
- Treat consecutive low-information frames as "redundant"
  and suitable for interleaving (like silence / redundant speech)
- Apply a frame-level version of DITMC:
    * If we see >= repetition_threshold_frames consecutive low-info frames:
        - At the threshold-th frame: send BATTERY OFF
        - All later frames in that run are interleavable (can carry data)
        - When the run ends: send BATTERY ON
- Compute:
    * total_voice_bytes
    * interleaved_bytes
    * overhead_bytes
    * number of segments
    * interleaving % and overhead %
    * enhanced utilization given a base utilization (e.g., 36%)

Author: ChatGPT ("Spark") for prem
"""

import os
import wave
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np


@dataclass
class SmartDITMCStats:
    total_voice_bytes: int
    interleaved_bytes: int
    overhead_bytes: int
    num_segments: int

    @property
    def interleaving_fraction(self) -> float:
        if self.total_voice_bytes == 0:
            return 0.0
        return self.interleaved_bytes / self.total_voice_bytes

    @property
    def overhead_fraction(self) -> float:
        if self.total_voice_bytes == 0:
            return 0.0
        return self.overhead_bytes / self.total_voice_bytes

    @property
    def interleaving_percent(self) -> float:
        return 100.0 * self.interleaving_fraction

    @property
    def overhead_percent(self) -> float:
        return 100.0 * self.overhead_fraction

    def enhanced_utilization(self, base_voice_utilization: float = 0.36) -> float:
        """
        Compute enhanced utilization assuming a base utilization for voice-only.
        ν_base = base_voice_utilization
        f = interleaving_fraction
        ν_eff = ν_base * (1 + f)
        """
        return base_voice_utilization * (1.0 + self.interleaving_fraction)


def load_wav_mono(path: str):
    """
    Load a mono WAV file and return (samples, sample_width_bytes, sample_rate).
    Supports 8-bit or 16-bit PCM.
    """
    with wave.open(path, 'rb') as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        nframes = wf.getnframes()

        if nch != 1:
            raise ValueError(f"{path}: expected mono WAV, found {nch} channels")

        raw = wf.readframes(nframes)

    if sw == 1:
        # 8-bit unsigned -> center to 0
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
    elif sw == 2:
        data = np.frombuffer(raw, dtype=np.int16)
    else:
        raise ValueError(f"{path}: unsupported sample width {sw * 8} bits")

    return data, sw, sr


def frame_signal(samples: np.ndarray, sr: int, frame_ms: float) -> np.ndarray:
    """
    Chop samples into non-overlapping frames of length frame_ms milliseconds.
    Returns a 2D array [num_frames, frame_len]. Last partial frame (if any)
    is dropped.
    """
    frame_len = int(round(sr * frame_ms / 1000.0))
    if frame_len <= 0:
        raise ValueError("frame_ms too small, frame length <= 0 samples")

    total_frames = len(samples) // frame_len
    if total_frames == 0:
        return np.empty((0, frame_len), dtype=samples.dtype)

    trimmed = samples[: total_frames * frame_len]
    frames = trimmed.reshape(total_frames, frame_len)
    return frames


def compute_frame_energy(frames: np.ndarray) -> np.ndarray:
    """
    Simple frame energy: mean of squared samples for each frame.
    """
    if frames.size == 0:
        return np.array([], dtype=np.float32)
    # Cast to float to avoid overflow
    frames_f = frames.astype(np.float32)
    energy = np.mean(frames_f * frames_f, axis=1)
    return energy


def classify_low_information_frames(
    energies: np.ndarray,
    energy_factor: float = 0.2,
) -> np.ndarray:
    """
    Classify frames as low-information based on energy.
    We use an adaptive threshold: frames with energy below
    (energy_factor * median_energy) are considered low-information.

    If median_energy == 0 (e.g., silent file), we fall back to a small constant.
    """
    if energies.size == 0:
        return np.array([], dtype=bool)

    median_energy = float(np.median(energies))
    if median_energy <= 0:
        # Completely silent or weird file -> everything considered low-info
        threshold = 1e-6
    else:
        threshold = energy_factor * median_energy

    low_info = energies <= threshold
    return low_info


def simulate_smart_ditmc(
    samples: np.ndarray,
    sample_width_bytes: int,
    sr: int,
    frame_ms: float = 10.0,
    repetition_threshold_frames: int = 4,
    battery_code_bytes: int = 2,
    energy_factor: float = 0.2,
) -> SmartDITMCStats:
    """
    Smart DITMC v2:

    - Split into frames of frame_ms ms
    - Compute frame energy
    - Classify low-information frames (energies below energy_factor * median)
    - Apply a frame-level DITMC:
        * A 'run' is a consecutive sequence of low-information frames.
        * When run length == repetition_threshold_frames -> start interleave (BATTERY OFF)
        * When run length > repetition_threshold_frames -> each additional frame's bytes
          are counted as interleavable
        * When the run breaks (frame becomes non-low-info) -> end interleave (BATTERY ON)
    """
    if samples.size == 0:
        return SmartDITMCStats(0, 0, 0, 0)

    total_bytes = samples.size * sample_width_bytes

    frames = frame_signal(samples, sr, frame_ms)
    if frames.size == 0:
        return SmartDITMCStats(total_bytes, 0, 0, 0)

    frame_len = frames.shape[1]
    energies = compute_frame_energy(frames)
    low_info = classify_low_information_frames(energies, energy_factor=energy_factor)

    interleaved_bytes = 0
    overhead_bytes = 0
    num_segments = 0

    in_interleave = False
    run_len = 0  # count of consecutive low-info frames

    def start_interleave():
        nonlocal in_interleave, overhead_bytes, num_segments
        if not in_interleave:
            in_interleave = True
            num_segments += 1
            overhead_bytes += battery_code_bytes  # BATTERY OFF

    def end_interleave():
        nonlocal in_interleave, overhead_bytes
        if in_interleave:
            in_interleave = False
            overhead_bytes += battery_code_bytes  # BATTERY ON

    for i, is_low in enumerate(low_info):
        if is_low:
            run_len += 1
        else:
            # run breaks
            run_len = 0
            end_interleave()
            continue

        # If we just reached the threshold, start interleave
        if run_len == repetition_threshold_frames:
            start_interleave()
        elif run_len > repetition_threshold_frames and in_interleave:
            # Additional low-info frames beyond threshold => interleavable
            interleaved_bytes += frame_len * sample_width_bytes

    # End of stream
    end_interleave()

    return SmartDITMCStats(
        total_voice_bytes=total_bytes,
        interleaved_bytes=interleaved_bytes,
        overhead_bytes=overhead_bytes,
        num_segments=num_segments,
    )


def analyze_folder_smart(
    folder: str,
    frame_ms: float = 10.0,
    repetition_threshold_frames: int = 4,
    energy_factor: float = 0.2,
    base_voice_util: float = 0.36,
):
    """
    Run Smart DITMC v2 on all .wav files in a folder.
    Print per-file and overall summary.
    """
    results: List[Tuple[str, SmartDITMCStats]] = []

    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".wav"):
            continue
        path = os.path.join(folder, name)
        try:
            samples, sw, sr = load_wav_mono(path)
        except Exception as e:
            print(f"[SKIP] {name}: {e}")
            continue

        stats = simulate_smart_ditmc(
            samples,
            sample_width_bytes=sw,
            sr=sr,
            frame_ms=frame_ms,
            repetition_threshold_frames=repetition_threshold_frames,
            energy_factor=energy_factor,
        )
        results.append((name, stats))

        util = stats.enhanced_utilization(base_voice_util)
        print(
            f"{name:40s} | Interleave = {stats.interleaving_percent:6.2f}%  "
            f"Overhead = {stats.overhead_percent:7.4f}%  "
            f"Segs = {stats.num_segments:4d}  "
            f"Util = {util*100:6.2f}%"
        )

    # Overall summary
    total_bytes = sum(st.total_voice_bytes for _, st in results)
    total_inter = sum(st.interleaved_bytes for _, st in results)
    total_over = sum(st.overhead_bytes for _, st in results)

    print("\n========== SMART DITMC v2 SUMMARY ==========")
    if total_bytes == 0:
        print("No valid WAV data found.")
        return

    inter_frac = total_inter / total_bytes
    over_frac = total_over / total_bytes

    inter_pct = 100.0 * inter_frac
    over_pct = 100.0 * over_frac

    overall_util = base_voice_util * (1.0 + inter_frac)

    print(f"Total voice bytes          : {total_bytes}")
    print(f"Total interleaved bytes    : {total_inter}  ({inter_pct:.2f}%)")
    print(f"Total overhead bytes       : {total_over}  ({over_pct:.4f}%)")
    print(f"Base channel utilization   : {base_voice_util*100:.2f}%")
    print(f"Enhanced utilization (Smart DITMC) : {overall_util*100:.2f}%")


if __name__ == "__main__":
    # Default settings for your project.
    # Adjust these if needed.
    folder = r"C:\\Users\\pyppr\\projects\\Data_Interleaving\\converted_wav"
    frame_ms = 10.0
    repetition_threshold_frames = 4
    energy_factor = 0.2
    base_voice_util = 0.36

    if not os.path.isdir(folder):
        print("Folder not found:", folder)
    else:
        analyze_folder_smart(
            folder,
            frame_ms=frame_ms,
            repetition_threshold_frames=repetition_threshold_frames,
            energy_factor=energy_factor,
            base_voice_util=base_voice_util,
        )
