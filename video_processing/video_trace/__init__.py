"""VideoTrace — video dataset QA toolkit."""

from __future__ import annotations

from video_trace.dataset_pipeline import DatasetSummary, load_sources, process_dataset, run_file, write_report_jsonl
from video_trace.video_metrics import VideoMetricsResult, analyze_video_path, hamming

__all__ = [
    "DatasetSummary",
    "VideoMetricsResult",
    "analyze_video_path",
    "hamming",
    "load_sources",
    "process_dataset",
    "run_file",
    "write_report_jsonl",
]

__version__ = "1.0.0"
