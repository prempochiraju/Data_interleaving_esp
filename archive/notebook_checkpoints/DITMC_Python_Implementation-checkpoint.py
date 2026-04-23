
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

def simulate_ditmc(samples, sample_width_bytes, repetition_threshold=4, battery_code_bytes=2):
    if samples.size == 0:
        return DITMCStats(0,0,0,0)

    total_bytes = samples.size * sample_width_bytes
    inter = 0
    over = 0
    segs = 0

    prev = samples[0]
    run = 1
    in_inter = False

    def start():
        nonlocal in_inter, over, segs
        if not in_inter:
            in_inter = True
            segs += 1
            over += battery_code_bytes

    def end():
        nonlocal in_inter, over
        if in_inter:
            in_inter = False
            over += battery_code_bytes

    for s in samples[1:]:
        if s == prev:
            run += 1
        else:
            end()
            run = 1
            prev = s

        if run == repetition_threshold:
            start()
        elif run > repetition_threshold and in_inter:
            inter += sample_width_bytes

    end()

    return DITMCStats(total_voice_bytes=total_bytes,
                       interleaved_bytes=inter,
                       overhead_bytes=over,
                       num_segments=segs)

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
