"""LumaTrace — trace luminance and quality along image sources in your dataset."""

from __future__ import annotations

from luma_trace.dataset_pipeline import (
    DatasetSummary,
    fetch_image_source,
    fetch_url,
    load_urls,
    process_dataset,
    run_file,
    write_report_jsonl,
)
from luma_trace.per_image_metrics import ImageMetricsResult, analyze_image_bytes, hamming

__all__ = [
    "DatasetSummary",
    "ImageMetricsResult",
    "analyze_image_bytes",
    "fetch_image_source",
    "fetch_url",
    "hamming",
    "load_urls",
    "process_dataset",
    "run_file",
    "write_report_jsonl",
]

__version__ = "1.0.0"
