
# DITMC_Python_Implementation.py
# Pure Hemant Purohit DITMC model in Python

import os
import wave
from dataclasses import dataclass
import numpy as np

@dataclass
class DITMCStats:
    total_voice_bytes: int
    interleaved_bytes: int
    overhead_bytes: int
    num_segments: int

    @property
    def interleaving_fraction(self):
        if self.total_voice_bytes == 0:
            return 0.0
        return self.interleaved_bytes / self.total_voice_bytes

    @property
    def overhead_fraction(self):
        if self.total_voice_bytes == 0:
            return 0.0
        return self.overhead_bytes / self.total_voice_bytes

    @property
    def interleaving_percent(self):
        return 100 * self.interleaving_fraction

    @property
    def overhead_percent(self):
        return 100 * self.overhead_fraction

def load_wav_mono(path):
    with wave.open(path, 'rb') as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        n = wf.getnframes()
        if nch != 1:
            raise ValueError("File must be mono")
        raw = wf.readframes(n)

    if sw == 1:
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
    elif sw == 2:
        data = np.frombuffer(raw, dtype=np.int16)
    else:
        raise ValueError("Unsupported bit depth")

    return data, sw

def simulate_ditmc(
    samples,
    sample_width_bytes,
    repetition_threshold=4,
    battery_code_bytes=2,
    quantize_bits=8,
    silence_threshold=None,
):
    """
    DITMC with:
      - optional coarse quantization (quantize_bits)
      - optional silence detection (silence_threshold)

    quantize_bits: number of bits after quantizing (e.g., 8 -> 256 levels).
    silence_threshold: if set, |sample| <= threshold is treated as silence.
    """

    if samples.size == 0:
        return DITMCStats(0, 0, 0, 0)

    # --- Quantize samples to lower resolution ---
    # Map to float [-1, 1] roughly, then to quantized levels.
    s = samples.astype(np.float32)
    max_abs = np.max(np.abs(s)) if np.max(np.abs(s)) > 0 else 1.0
    s_norm = s / max_abs

    levels = 2 ** quantize_bits
    s_q = np.round((s_norm + 1.0) * (levels - 1) / 2.0).astype(np.int32)

    # Optional silence mask *on original* or quantized values
    if silence_threshold is not None:
        silence_mask = (np.abs(samples) <= silence_threshold)
    else:
        silence_mask = None

    total_bytes = samples.size * sample_width_bytes
    interleaved_bytes = 0
    overhead_bytes = 0
    num_segments = 0

    prev = s_q[0]
    run_len = 1
    in_interleave = False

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

    for i in range(1, len(s_q)):
        cur = s_q[i]

        if silence_mask is not None and silence_mask[i] and silence_mask[i - 1]:
            # consecutive "silent" samples → treat as same run
            same = True
        else:
            same = (cur == prev)

        if same:
            run_len += 1
        else:
            # run ended
            end_interleave()
            run_len = 1
            prev = cur

        if run_len == repetition_threshold:
            start_interleave()
        elif run_len > repetition_threshold and in_interleave:
            interleaved_bytes += sample_width_bytes

    end_interleave()

    return DITMCStats(
        total_voice_bytes=total_bytes,
        interleaved_bytes=interleaved_bytes,
        overhead_bytes=overhead_bytes,
        num_segments=num_segments,
    )


if __name__ == "__main__":
    folder = r"C:\Users\pyppr\projects\Data_Interleaving\converted_wav"
    if not os.path.isdir(folder):
        print("Folder not found:", folder)
    else:
        results = []
        for f in os.listdir(folder):
            if f.lower().endswith(".wav"):
                path = os.path.join(folder, f)
                samples, sw = load_wav_mono(path)
                stats = simulate_ditmc(samples, sw)
                results.append((f, stats))
                print(f"{f:40s} | Interleave = {stats.interleaving_percent:6.2f}% | Overhead = {stats.overhead_percent:7.4f}% | Segments = {stats.num_segments}")

        total_b = sum(s.total_voice_bytes for _, s in results)
        total_i = sum(s.interleaved_bytes for _, s in results)
        total_o = sum(s.overhead_bytes for _, s in results)

        if total_b > 0:
            print("\n===== SUMMARY =====")
            print("Total voice bytes :", total_b)
            print("Total interleaved :", total_i, f"({100*total_i/total_b:.2f}%)")
            print("Total overhead    :", total_o, f"({100*total_o/total_b:.4f}%)")
