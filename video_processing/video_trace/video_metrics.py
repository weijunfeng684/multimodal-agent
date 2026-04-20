"""Per-video metrics and clean-record heuristics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import imagehash
import numpy as np
from PIL import Image


@dataclass
class VideoMetricsResult:
    """Per-video output row."""

    source: str
    ok: bool
    error: str | None = None
    width: int = 0
    height: int = 0
    R_k: int = 0
    FPS_k: float | None = None
    S_k: float | None = None
    dynamic_range: float | None = None
    duration_sec: float | None = None
    frame_count: int | None = None
    video_phash: str | None = None
    clean_flags: dict[str, bool] = field(default_factory=dict)
    is_clean: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


def _sample_indices(total_frames: int, sample_count: int) -> list[int]:
    """Uniformly sample frame indices."""
    if total_frames <= 0:
        return []
    n = max(1, min(sample_count, total_frames))
    if n == 1:
        return [0]
    return [int(round(i * (total_frames - 1) / (n - 1))) for i in range(n)]


def _laplacian_sharpness(gray: np.ndarray) -> float:
    """Laplacian-variance sharpness."""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _dynamic_range_frame(gray: np.ndarray) -> float:
    """Frame dynamic range = P95 - P5."""
    g = gray.astype(np.float32)
    p95 = float(np.percentile(g, 95))
    p5 = float(np.percentile(g, 5))
    return p95 - p5


def _noise_level(gray: np.ndarray) -> float:
    """Residual noise proxy."""
    g = gray.astype(np.float32)
    den = cv2.GaussianBlur(g, (3, 3), 0)
    residual = g - den
    return float(np.std(residual))


def _frame_phash(frame_bgr: np.ndarray) -> str:
    """Compute pHash for one frame."""
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    return str(imagehash.phash(pil))


def _majority_hash(hex_hashes: list[str]) -> str | None:
    """Aggregate frame hashes by bit majority vote."""
    if not hex_hashes:
        return None
    bit_rows: list[np.ndarray] = []
    for h in hex_hashes:
        raw = np.frombuffer(bytes.fromhex(h), dtype=np.uint8)
        bit_rows.append(np.unpackbits(raw))
    bits = np.array(bit_rows, dtype=np.uint8)
    bit_sum = bits.sum(axis=0)
    majority = (bit_sum * 2 >= len(hex_hashes)).astype(np.uint8)
    packed = np.packbits(majority).tobytes().hex()
    return packed


def _is_static_video(frame_gray_list: list[np.ndarray], max_mean_abs_diff: float) -> bool:
    """Detect long static content by frame difference."""
    if len(frame_gray_list) < 2:
        return False
    diffs: list[float] = []
    for i in range(len(frame_gray_list) - 1):
        a = frame_gray_list[i].astype(np.float32)
        b = frame_gray_list[i + 1].astype(np.float32)
        diffs.append(float(np.mean(np.abs(a - b))))
    return float(np.median(diffs)) < max_mean_abs_diff


def _metadata_relevant(meta: dict[str, Any], task_keywords: list[str]) -> bool:
    """Keyword-based relevance check."""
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
    """Metadata consistency heuristic."""
    title = str(meta.get("title", "")).strip().lower()
    desc = str(meta.get("description", "")).strip().lower()
    label = str(meta.get("label", "")).strip().lower()
    if not any((title, desc, label)):
        return True
    fields = [x for x in (title, desc, label) if x]
    if len(fields) < 2:
        return True
    toks = [set(f.split()) for f in fields]
    inter = toks[0]
    for t in toks[1:]:
        inter = inter.intersection(t)
    return len(inter) > 0


def analyze_video_path(
    source: str,
    video_path: str,
    clean_params: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> VideoMetricsResult:
    """Analyze one decoded video file and return all metrics."""
    out = VideoMetricsResult(source=source, ok=False, meta=meta or {})
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        out.error = "video open failed"
        return out
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        out.width = width
        out.height = height
        out.R_k = width * height
        out.FPS_k = fps if fps > 0 else None
        out.frame_count = frame_count if frame_count > 0 else None
        if out.FPS_k is not None and out.frame_count is not None:
            out.duration_sec = out.frame_count / out.FPS_k if out.FPS_k > 0 else None

        sample_count = int(clean_params.get("sample_frames", 24))
        idxs = _sample_indices(max(frame_count, 1), sample_count)
        if not idxs:
            out.error = "no frame to sample"
            return out

        sharpness_values: list[float] = []
        dynamic_values: list[float] = []
        noises: list[float] = []
        black_ratios: list[float] = []
        white_ratios: list[float] = []
        frame_hashes: list[str] = []
        sampled_gray: list[np.ndarray] = []

        for idx in idxs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            sampled_gray.append(gray)
            sharpness_values.append(_laplacian_sharpness(gray))
            dynamic_values.append(_dynamic_range_frame(gray))
            noises.append(_noise_level(gray))
            g = gray.astype(np.float32) / 255.0
            black_ratios.append(float(np.mean(g < 0.03)))
            white_ratios.append(float(np.mean(g > 0.97)))
            try:
                frame_hashes.append(_frame_phash(frame))
            except Exception:
                pass

        if not sharpness_values:
            out.error = "sample decode failed"
            return out

        out.S_k = float(np.median(sharpness_values))
        out.dynamic_range = float(np.median(dynamic_values))
        out.video_phash = _majority_hash(frame_hashes)
        out.ok = True

        min_pixels = int(clean_params.get("min_pixels", 320 * 240))
        min_short_edge = int(clean_params.get("min_short_edge", 240))
        min_fps = float(clean_params.get("min_fps", 8.0))
        min_sharpness = float(clean_params.get("min_sharpness", 35.0))
        min_dynamic = float(clean_params.get("min_dynamic_range", 25.0))
        max_noise = float(clean_params.get("max_noise_std", 35.0))
        max_black = float(clean_params.get("max_black_ratio", 0.98))
        max_white = float(clean_params.get("max_white_ratio", 0.98))
        max_static_diff = float(clean_params.get("max_static_mad", 1.5))
        min_duration = float(clean_params.get("min_duration_sec", 0.5))
        task_keywords = [str(x) for x in clean_params.get("task_keywords", [])]

        short_edge = min(width, height)
        median_noise = float(np.median(noises))
        median_black = float(np.median(black_ratios))
        median_white = float(np.median(white_ratios))
        is_static = _is_static_video(sampled_gray, max_static_diff)

        flags: dict[str, bool] = {}

        flags["file_normal"] = (
            out.ok
            and (out.duration_sec is None or out.duration_sec >= min_duration)
            and len(sampled_gray) >= max(2, min(6, sample_count // 3))
        )

        clear_checks = 0
        if out.S_k is not None and out.S_k >= min_sharpness:
            clear_checks += 1
        if out.dynamic_range is not None and out.dynamic_range >= min_dynamic:
            clear_checks += 1
        if median_noise <= max_noise:
            clear_checks += 1
        flags["content_clear"] = clear_checks >= 2

        flags["subject_valid"] = (
            out.R_k >= min_pixels
            and short_edge >= min_short_edge
            and (out.FPS_k is None or out.FPS_k >= min_fps)
            and median_black <= max_black
            and median_white <= max_white
            and (not is_static)
        )

        flags["task_relevant"] = _metadata_relevant(out.meta, task_keywords)

        flags["annotation_basic_ok"] = _metadata_consistent(out.meta)

        out.clean_flags = flags
        out.is_clean = all(flags.values())
        return out
    except Exception as e:
        out.error = str(e)
        return out
    finally:
        cap.release()


def hamming(a: str | None, b: str | None) -> int:
    """Hamming distance on hex hashes."""
    if not a or not b:
        return 999
    ha = imagehash.hex_to_hash(a)
    hb = imagehash.hex_to_hash(b)
    return ha - hb
