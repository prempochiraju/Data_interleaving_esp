from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import wave

import numpy as np


@dataclass
class DITMCStats:
    total_voice_bytes: int
    interleaved_bytes: int
    overhead_bytes: int
    num_segments: int

    @property
    def interleaving_fraction(self) -> float:
        return 0.0 if self.total_voice_bytes == 0 else self.interleaved_bytes / self.total_voice_bytes

    @property
    def overhead_fraction(self) -> float:
        return 0.0 if self.total_voice_bytes == 0 else self.overhead_bytes / self.total_voice_bytes

    @property
    def interleaving_percent(self) -> float:
        return 100.0 * self.interleaving_fraction

    @property
    def overhead_percent(self) -> float:
        return 100.0 * self.overhead_fraction

    def to_dict(self) -> dict[str, float | int]:
        data = asdict(self)
        data["interleaving_percent"] = round(self.interleaving_percent, 4)
        data["overhead_percent"] = round(self.overhead_percent, 4)
        return data


@dataclass
class SmartDITMCStats(DITMCStats):
    def enhanced_utilization(self, base_voice_utilization: float = 0.36) -> float:
        return base_voice_utilization * (1.0 + self.interleaving_fraction)

    def to_dict(self, base_voice_utilization: float = 0.36) -> dict[str, float | int]:
        data = super().to_dict()
        data["enhanced_utilization_percent"] = round(
            100.0 * self.enhanced_utilization(base_voice_utilization),
            4,
        )
        return data


def load_wav_mono(path: Path) -> tuple[np.ndarray, int, int]:
    """Load a mono WAV file and return samples, sample width in bytes, and sample rate."""
    with wave.open(str(path), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        sample_rate = wav_file.getframerate()
        frame_count = wav_file.getnframes()

        if channels != 1:
            raise ValueError(f"{path.name}: expected mono WAV, found {channels} channels")

        raw = wav_file.readframes(frame_count)

    if sample_width == 1:
        samples = np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128
    elif sample_width == 2:
        samples = np.frombuffer(raw, dtype=np.int16)
    else:
        raise ValueError(f"{path.name}: unsupported sample width {sample_width * 8} bits")

    return samples, sample_width, sample_rate


def encode_pcm_bytes(samples: np.ndarray, sample_width_bytes: int) -> bytes:
    """Convert normalized sample arrays back into the raw PCM byte stream used by WAV payloads."""
    if sample_width_bytes == 1:
        return (samples.astype(np.int16) + 128).clip(0, 255).astype(np.uint8).tobytes()
    if sample_width_bytes == 2:
        return samples.astype(np.int16).tobytes()
    raise ValueError(f"Unsupported sample width {sample_width_bytes * 8} bits")


def detect_silence_byte_values(sample_width_bytes: int) -> set[int]:
    """
    Return byte values that represent the default PCM silence baseline.

    Assumption:
    - 8-bit PCM silence is unsigned midpoint 128.
    - 16-bit PCM silence is encoded as zero-valued bytes.
    """
    if sample_width_bytes == 1:
        return {128}
    if sample_width_bytes == 2:
        return {0}
    raise ValueError(f"Unsupported sample width {sample_width_bytes * 8} bits")


def simulate_paper_ditmc_bytes(
    voice_bytes: bytes,
    *,
    repetition_threshold: int = 4,
    battery_code_bytes: int = 2,
    preserve_first_byte_only: bool = True,
    silence_byte_values: set[int] | None = None,
) -> DITMCStats:
    """
    Paper-aligned DITMC approximation on a byte stream.

    The paper states that when repetition of bytes is four or more, a BATTERY OFF
    code is transmitted after the first voice byte, repeated bytes are suppressed,
    and BATTERY ON is sent when the repetition ends. Silence bytes are treated the
    same way because they are another source of redundant channel occupancy.

    Assumptions retained explicitly:
    - We model the procedure on the PCM byte stream extracted from a mono WAV file.
    - A repeated run that reaches the threshold contributes all but the first byte
      as interleavable when ``preserve_first_byte_only`` is true.
    - BATTERY OFF and BATTERY ON each cost ``battery_code_bytes`` bytes.
    """
    if not voice_bytes:
        return DITMCStats(0, 0, 0, 0)

    total_bytes = len(voice_bytes)
    interleaved_bytes = 0
    overhead_bytes = 0
    num_segments = 0
    silence_byte_values = silence_byte_values or set()

    def classify(byte_value: int) -> tuple[str, int]:
        if byte_value in silence_byte_values:
            return ("silence", byte_value)
        return ("value", byte_value)

    run_key = classify(voice_bytes[0])
    run_length = 1

    def finalize_run(length: int) -> None:
        nonlocal interleaved_bytes, overhead_bytes, num_segments
        if length < repetition_threshold:
            return

        num_segments += 1
        overhead_bytes += 2 * battery_code_bytes
        preserved = 1 if preserve_first_byte_only else repetition_threshold - 1
        interleaved_bytes += max(0, length - preserved)

    for byte_value in voice_bytes[1:]:
        current_key = classify(byte_value)
        if current_key == run_key:
            run_length += 1
            continue

        finalize_run(run_length)
        run_key = current_key
        run_length = 1

    finalize_run(run_length)

    return DITMCStats(total_bytes, interleaved_bytes, overhead_bytes, num_segments)


def simulate_ditmc(
    samples: np.ndarray,
    sample_width_bytes: int,
    repetition_threshold: int = 4,
    battery_code_bytes: int = 2,
) -> DITMCStats:
    """
    Run the paper-oriented DITMC approximation on WAV PCM bytes.

    This function intentionally defaults to the PDF-driven byte-oriented behavior
    rather than the earlier quantized sample heuristic.
    """
    voice_bytes = encode_pcm_bytes(samples, sample_width_bytes)
    silence_byte_values = detect_silence_byte_values(sample_width_bytes)
    return simulate_paper_ditmc_bytes(
        voice_bytes,
        repetition_threshold=repetition_threshold,
        battery_code_bytes=battery_code_bytes,
        silence_byte_values=silence_byte_values,
    )


def frame_signal(samples: np.ndarray, sample_rate: int, frame_ms: float) -> np.ndarray:
    """Split a signal into fixed non-overlapping frames."""
    frame_length = int(round(sample_rate * frame_ms / 1000.0))
    if frame_length <= 0:
        raise ValueError("frame_ms produced a frame length of 0")

    frame_count = len(samples) // frame_length
    if frame_count == 0:
        return np.empty((0, frame_length), dtype=samples.dtype)

    trimmed = samples[: frame_count * frame_length]
    return trimmed.reshape(frame_count, frame_length)


def classify_low_information_frames(energies: np.ndarray, energy_factor: float = 0.2) -> np.ndarray:
    """Label low-energy frames as low-information."""
    if energies.size == 0:
        return np.array([], dtype=bool)

    median_energy = float(np.median(energies))
    threshold = 1e-6 if median_energy <= 0 else energy_factor * median_energy
    return energies <= threshold


def simulate_smart_ditmc(
    samples: np.ndarray,
    sample_width_bytes: int,
    sample_rate: int,
    frame_ms: float = 10.0,
    repetition_threshold_frames: int = 4,
    battery_code_bytes: int = 2,
    energy_factor: float = 0.2,
) -> SmartDITMCStats:
    """Run the frame-based smart DITMC approximation."""
    if samples.size == 0:
        return SmartDITMCStats(0, 0, 0, 0)

    total_bytes = samples.size * sample_width_bytes
    frames = frame_signal(samples, sample_rate, frame_ms)
    if frames.size == 0:
        return SmartDITMCStats(total_bytes, 0, 0, 0)

    energies = np.mean(frames.astype(np.float32) ** 2, axis=1)
    low_information = classify_low_information_frames(energies, energy_factor=energy_factor)

    interleaved_bytes = 0
    overhead_bytes = 0
    num_segments = 0
    in_interleave = False
    run_length = 0
    frame_byte_size = frames.shape[1] * sample_width_bytes

    def start_interleave() -> None:
        nonlocal in_interleave, overhead_bytes, num_segments
        if not in_interleave:
            in_interleave = True
            num_segments += 1
            overhead_bytes += battery_code_bytes

    def end_interleave() -> None:
        nonlocal in_interleave, overhead_bytes
        if in_interleave:
            in_interleave = False
            overhead_bytes += battery_code_bytes

    for is_low_information in low_information:
        if is_low_information:
            run_length += 1
        else:
            run_length = 0
            end_interleave()
            continue

        if run_length == repetition_threshold_frames:
            start_interleave()
        elif run_length > repetition_threshold_frames and in_interleave:
            interleaved_bytes += frame_byte_size

    end_interleave()
    return SmartDITMCStats(total_bytes, interleaved_bytes, overhead_bytes, num_segments)
