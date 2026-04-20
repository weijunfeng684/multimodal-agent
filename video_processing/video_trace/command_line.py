"""CLI for VideoTrace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from video_trace.dataset_pipeline import run_file


def main() -> None:
    p = argparse.ArgumentParser(
        prog="videotrace",
        description=(
            "VideoTrace — video dataset QA: R_k, U, FPS_k, S_k, dynamic_range, N_clean."
        ),
    )
    p.add_argument("--input", type=Path, help="CSV / XLSX / JSON / JSONL with video source field")
    p.add_argument("--source-field", default="url", help="Video source field name, e.g. url or path")
    p.add_argument("--out", type=Path, help="Output JSONL path")
    p.add_argument("--phash-threshold", type=int, default=8, help="Near-duplicate merge threshold")
    p.add_argument("--workers", type=int, default=4, help="Parallel workers")
    p.add_argument(
        "--clean-params",
        type=str,
        default="",
        help='JSON overrides, e.g. {"task_keywords":["car"],"sample_frames":32}',
    )
    args = p.parse_args()
    clean_overrides = json.loads(args.clean_params) if args.clean_params.strip() else {}

    if args.input and args.out:
        run_file(
            args.input,
            args.source_field,
            args.out,
            phash_threshold=args.phash_threshold,
            max_workers=args.workers,
            clean_params=clean_overrides,
        )
        summary_path = args.out.with_suffix(".summary.json")
        print(summary_path.read_text(encoding="utf-8"))
        return

    p.print_help()


if __name__ == "__main__":
    main()
