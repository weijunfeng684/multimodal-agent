"""AudioTrace — audio dataset QA toolkit."""

from __future__ import annotations

from audio_trace.audio_metrics import AudioMetricsResult, analyze_audio_path, compute_clip_ratio, estimate_snr_db
from audio_trace.dataset_pipeline import DatasetSummary, load_sources, process_dataset, run_file, write_report_jsonl

__all__ = [
    "DatasetSummary",
    "AudioMetricsResult",
    "analyze_audio_path",
    "estimate_snr_db",
    "compute_clip_ratio",
    "load_sources",
    "process_dataset",
    "run_file",
    "write_report_jsonl",
]

__version__ = "1.0.0"
