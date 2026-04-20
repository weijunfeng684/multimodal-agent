"""Per-audio metrics and clean-record heuristics."""

from __future__ import annotations

import hashlib
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


@dataclass
class AudioMetricsResult:
    """Per-audio output row."""

    source: str
    ok: bool
    error: str | None = None
    duration_sec: float | None = None
    channels: int | None = None
    sample_count: int | None = None
    SNR_dB: float | None = None
    D_clip: float | None = None
    P_sr: int | None = None
    P_bd: int | None = None
    P_br: float | None = None
    rms: float | None = None
    active_ratio: float | None = None
    silence_ratio: float | None = None
    audio_signature: str | None = None
    clean_flags: dict[str, bool] = field(default_factory=dict)
    is_clean: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


_SUBTYPE_TO_BITS = {
    "PCM_S8": 8,
    "PCM_U8": 8,
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "PCM_FLOAT": 32,
    "FLOAT": 32,
    "DOUBLE": 64,
    "PCM_S16LE": 16,
    "PCM_S24LE": 24,
    "PCM_S32LE": 32,
}


def _to_mono(samples: np.ndarray) -> np.ndarray:
    """Convert multi-channel audio to mono by averaging channels."""
    if samples.ndim == 1:
        return samples.astype(np.float32, copy=False)
    return np.mean(samples.astype(np.float32), axis=1)


def _frame_rms(x: np.ndarray, frame_size: int, hop_size: int) -> np.ndarray:
    """Compute frame-wise RMS for activity/silence and SNR estimation."""
    if len(x) < frame_size:
        pad = np.zeros(frame_size, dtype=np.float32)
        pad[: len(x)] = x
        return np.array([float(np.sqrt(np.mean(pad**2)))], dtype=np.float32)
    values: list[float] = []
    for start in range(0, len(x) - frame_size + 1, hop_size):
        frame = x[start : start + frame_size]
        values.append(float(np.sqrt(np.mean(frame**2))))
    return np.array(values, dtype=np.float32)


def estimate_snr_db(mono: np.ndarray, sr: int, frame_ms: float = 20.0, eps: float = 1e-12) -> float:
    """Blind SNR estimation from frame energy distribution."""
    frame_size = max(64, int(sr * frame_ms / 1000.0))
    hop_size = max(32, frame_size // 2)
    frame_rms = _frame_rms(mono, frame_size, hop_size)
    frame_power = np.square(frame_rms.astype(np.float64))
    if frame_power.size == 0:
        return 0.0
    p20 = float(np.percentile(frame_power, 20))
    p80 = float(np.percentile(frame_power, 80))
    noise_power = max(p20, eps)
    signal_power = max(p80, noise_power + eps)
    return float(10.0 * np.log10(signal_power / noise_power))


def compute_clip_ratio(mono: np.ndarray, clip_threshold: float = 0.99) -> float:
    """D_clip = N_clip / N where N_clip counts samples with |x[n]| >= threshold."""
    if mono.size == 0:
        return 1.0
    n_clip = int(np.sum(np.abs(mono) >= float(clip_threshold)))
    return float(n_clip / mono.size)


def _resample_linear(x: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or x.size == 0:
        return x
    duration = x.size / float(src_sr)
    dst_n = max(1, int(round(duration * dst_sr)))
    src_t = np.linspace(0.0, duration, num=x.size, endpoint=False, dtype=np.float64)
    dst_t = np.linspace(0.0, duration, num=dst_n, endpoint=False, dtype=np.float64)
    return np.interp(dst_t, src_t, x).astype(np.float32)


def _audio_signature(mono: np.ndarray, sr: int, max_seconds: float = 60.0) -> str | None:
    """Build content signature for dedup: mono -> resample(8k) -> normalize -> int16 -> sha1."""
    if mono.size == 0:
        return None
    max_n = int(max_seconds * sr)
    x = mono[:max_n] if max_n > 0 else mono
    x = _resample_linear(x, sr, 8000)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak > 0:
        x = x / peak
    q = np.clip(np.round(x * 32767.0), -32768, 32767).astype(np.int16)
    return hashlib.sha1(q.tobytes()).hexdigest()


def _metadata_relevant(meta: dict[str, Any], task_keywords: list[str]) -> bool:
    if not task_keywords:
        return True
    text_parts = []
    for k in ("title", "description", "label"):
        v = meta.get(k)
        if isinstance(v, str) and v.strip():
            text_parts.append(v.strip().lower())
    if not text_parts:
        return False
    joined = " ".join(text_parts)
    return any(kw.lower() in joined for kw in task_keywords)


def _metadata_consistent(meta: dict[str, Any]) -> bool:
    title = str(meta.get("title", "")).strip().lower()
    desc = str(meta.get("description", "")).strip().lower()
    label = str(meta.get("label", "")).strip().lower()
    if not any((title, desc, label)):
        return True
    if label:
        return True
    if title and desc:
        return len(set(title.split()).intersection(set(desc.split()))) > 0
    return True


def _bit_depth_from_file(file_path: str, sf_subtype: str | None) -> int | None:
    """Prefer codec subtype mapping; fallback to WAV sample width."""
    if sf_subtype in _SUBTYPE_TO_BITS:
        return _SUBTYPE_TO_BITS[sf_subtype]
    try:
        with wave.open(file_path, "rb") as wf:
            return wf.getsampwidth() * 8
    except Exception:
        return None


def analyze_audio_path(
    source: str,
    file_path: str,
    clean_params: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> AudioMetricsResult:
    """End-to-end single-audio analysis."""
    out = AudioMetricsResult(source=source, ok=False, meta=meta or {})
    try:
        info = sf.info(file_path)
        data, sr = sf.read(file_path, always_2d=False, dtype="float32")
        if data is None:
            out.error = "audio decode failed"
            return out
        mono = _to_mono(np.asarray(data, dtype=np.float32))
        if mono.size == 0:
            out.error = "empty audio"
            return out

        out.ok = True
        out.P_sr = int(sr)
        out.channels = int(info.channels) if info.channels else (1 if data.ndim == 1 else int(data.shape[1]))
        out.sample_count = int(mono.size)
        out.duration_sec = float(mono.size / sr) if sr > 0 else None

        peak = float(np.max(np.abs(mono)))
        if peak > 1.0:
            mono = mono / peak

        clip_threshold = float(clean_params.get("clip_threshold", 0.99))
        out.D_clip = compute_clip_ratio(mono, clip_threshold=clip_threshold)
        out.SNR_dB = estimate_snr_db(mono, sr)
        out.audio_signature = _audio_signature(mono, sr)
        out.rms = float(np.sqrt(np.mean(np.square(mono.astype(np.float64)))))

        frame_ms = float(clean_params.get("activity_frame_ms", 20.0))
        frame_size = max(64, int(sr * frame_ms / 1000.0))
        hop_size = max(32, frame_size // 2)
        frame_rms = _frame_rms(mono, frame_size, hop_size)
        active_thr = float(clean_params.get("active_rms_threshold", 0.01))
        silence_thr = float(clean_params.get("silence_rms_threshold", 0.002))
        out.active_ratio = float(np.mean(frame_rms >= active_thr))
        out.silence_ratio = float(np.mean(frame_rms <= silence_thr))

        out.P_bd = _bit_depth_from_file(file_path, info.subtype)
        if out.duration_sec and out.duration_sec > 0:
            file_bits = Path(file_path).stat().st_size * 8.0
            out.P_br = float(file_bits / out.duration_sec)

        min_duration = float(clean_params.get("min_duration_sec", 0.5))
        min_snr_db = float(clean_params.get("min_snr_db", 10.0))
        max_clip_ratio = float(clean_params.get("max_clip_ratio", 0.01))
        min_sample_rate = int(clean_params.get("min_sample_rate", 8000))
        min_bit_depth = int(clean_params.get("min_bit_depth", 16))
        min_active_ratio = float(clean_params.get("min_active_ratio", 0.05))
        max_silence_ratio = float(clean_params.get("max_silence_ratio", 0.95))
        task_keywords = [str(x) for x in clean_params.get("task_keywords", [])]

        flags: dict[str, bool] = {}
        flags["file_normal"] = bool(
            out.ok
            and out.duration_sec is not None
            and out.duration_sec >= min_duration
            and np.isfinite(mono).all()
        )
        flags["content_clear"] = bool(
            out.SNR_dB is not None
            and out.SNR_dB >= min_snr_db
            and out.D_clip is not None
            and out.D_clip <= max_clip_ratio
        )
        flags["subject_valid"] = bool(
            out.P_sr is not None
            and out.P_sr >= min_sample_rate
            and (out.P_bd is None or out.P_bd >= min_bit_depth)
            and out.active_ratio is not None
            and out.active_ratio >= min_active_ratio
            and out.silence_ratio is not None
            and out.silence_ratio <= max_silence_ratio
        )
        flags["task_relevant"] = bool(_metadata_relevant(out.meta, task_keywords))
        flags["annotation_basic_ok"] = bool(_metadata_consistent(out.meta))
        out.clean_flags = flags

        obvious_failure = (
            (out.duration_sec is not None and out.duration_sec < min_duration)
            or (out.D_clip is not None and out.D_clip > max(max_clip_ratio * 5.0, 0.05))
            or (out.SNR_dB is not None and out.SNR_dB < min_snr_db - 8.0)
            or (out.active_ratio is not None and out.active_ratio < min_active_ratio * 0.4)
            or (out.silence_ratio is not None and out.silence_ratio > min(0.995, max_silence_ratio + 0.03))
        )
        pass_count = sum(1 for v in flags.values() if v)
        out.is_clean = bool((not obvious_failure) and pass_count >= 3 and flags["file_normal"])
        return out
    except Exception as e:
        out.error = str(e)
        return out
