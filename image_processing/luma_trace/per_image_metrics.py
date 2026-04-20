"""Per-image metrics: resolution, pHash, blind SNR, Laplacian sharpness, clean heuristics."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import imagehash
import numpy as np
from PIL import Image, ImageStat


@dataclass
class ImageMetricsResult:
    """One row of per-image QA output.

    R_k: total pixels (width * height).
    SNR_dB: blind estimate, not ground-truth sensor SNR.
    S_k: Laplacian variance (higher often means sharper).
    """

    source: str
    ok: bool
    error: str | None = None
    width: int = 0
    height: int = 0
    R_k: int = 0
    phash: str | None = None
    SNR_dB: float | None = None
    S_k: float | None = None
    clean_flags: dict[str, bool] = field(default_factory=dict)
    is_clean: bool = False

    @property
    def url(self) -> str:
        """Backward-compatible alias of `source`."""
        return self.source


def _pil_to_gray_bgr(img: Image.Image) -> tuple[np.ndarray, np.ndarray]:
    """RGB PIL image -> grayscale + BGR ndarray for OpenCV."""
    rgb = np.array(img.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return gray, bgr


def estimate_snr_db(gray: np.ndarray, blur_ksize: int = 5, noise_floor: float = 1e-8) -> float:
    """Blind SNR: treat Gaussian blur as signal, residual as noise, ratio in dB.

    noise_floor avoids exploding dB on perfectly flat regions.
    """
    g = gray.astype(np.float64)
    k = blur_ksize | 1
    blurred = cv2.GaussianBlur(g, (k, k), 0)
    noise = g - blurred
    signal_power = float(np.mean(blurred**2)) + 1e-12
    raw_noise = float(np.mean(noise**2))
    noise_power = max(raw_noise, signal_power * noise_floor, 1e-12)
    ratio = signal_power / noise_power
    return 10.0 * math.log10(max(ratio, 1e-12))


def laplacian_sharpness(gray: np.ndarray) -> float:
    """Variance of Laplacian — classic no-reference sharpness proxy."""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _uniform_frame_like(gray: np.ndarray, margin_ratio: float = 0.06) -> bool:
    """True if borders look like solid letterbox bars vs inner content."""
    h, w = gray.shape[:2]
    mx = max(1, int(min(h, w) * margin_ratio))
    edge = np.concatenate(
        [
            gray[:mx, :].ravel(),
            gray[-mx:, :].ravel(),
            gray[:, :mx].ravel(),
            gray[:, -mx:].ravel(),
        ]
    )
    inner = gray[mx : h - mx, mx : w - mx]
    if inner.size == 0:
        return False
    e_std = float(np.std(edge))
    i_std = float(np.std(inner))
    e_mean = float(np.mean(edge))
    i_mean = float(np.mean(inner))
    return e_std < 4.0 and i_std > 10.0 and abs(e_mean - i_mean) > 20.0


def _placeholder_like(gray: Image.Image | np.ndarray) -> bool:
    """Tiny or almost flat image — often placeholder / test pattern."""
    if isinstance(gray, Image.Image):
        stat = ImageStat.Stat(gray.convert("L"))
        std = stat.stddev[0]
        w, h = gray.size
    else:
        std = float(np.std(gray))
        h, w = gray.shape[:2]
    if w * h < 32 * 32:
        return True
    return std < 2.0


def _severe_occlusion_heuristic(gray: np.ndarray) -> bool:
    """Very large near-black or near-white fractions — suspicious occlusion or broken image."""
    g = gray.astype(np.float32) / 255.0
    black = float(np.mean(g < 0.03))
    white = float(np.mean(g > 0.97))
    return black > 0.45 or white > 0.55


def analyze_image_bytes(source: str, data: bytes, clean_params: dict[str, Any]) -> ImageMetricsResult:
    """Decode bytes; fill metrics and clean_flags."""
    out = ImageMetricsResult(source=source, ok=False)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:
        out.error = str(e)
        return out

    w, h = img.size
    out.width, out.height = w, h
    out.R_k = w * h
    out.ok = True

    try:
        ph = imagehash.phash(img)
        out.phash = str(ph)
    except Exception:
        out.phash = None

    gray, _ = _pil_to_gray_bgr(img)
    out.SNR_dB = estimate_snr_db(gray)
    out.S_k = laplacian_sharpness(gray)

    min_pixels = int(clean_params.get("min_pixels", 80_000))
    min_short_edge = int(clean_params.get("min_short_edge", 160))
    min_snr_db = float(clean_params.get("min_snr_db", 14.0))
    min_sharpness = float(clean_params.get("min_sharpness", 25.0))
    short_edge = min(w, h)
    flags: dict[str, bool] = {}
    flags["readable"] = True
    flags["not_tiny"] = out.R_k >= min_pixels and short_edge >= min_short_edge
    flags["not_placeholder"] = not _placeholder_like(img)
    flags["snr_ok"] = out.SNR_dB is not None and out.SNR_dB >= min_snr_db
    flags["sharp_ok"] = out.S_k is not None and out.S_k >= min_sharpness
    flags["border_ok"] = not _uniform_frame_like(gray)
    flags["not_extreme_occlusion"] = not _severe_occlusion_heuristic(gray)

    small = cv2.resize(gray, (max(w // 4, 8), max(h // 4, 8)), interpolation=cv2.INTER_AREA)
    back = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    block_loss = float(np.mean(np.abs(gray.astype(np.float32) - back.astype(np.float32))))
    flags["not_heavy_block"] = block_loss < float(clean_params.get("max_blockiness_mean_diff", 18.0))

    out.clean_flags = flags
    out.is_clean = all(flags.values())
    return out


def hamming(a: str | None, b: str | None) -> int:
    """Hamming distance between two pHash hex strings; large sentinel if missing."""
    if not a or not b:
        return 999
    ha = imagehash.hex_to_hash(a)
    hb = imagehash.hex_to_hash(b)
    return ha - hb
