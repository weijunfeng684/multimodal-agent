"""Command-line interface (argparse) for LumaTrace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from luma_trace.dataset_pipeline import run_file


def main() -> None:
    p = argparse.ArgumentParser(
        prog="lumatrace",
        description=(
            "LumaTrace — image dataset QA: resolution, pHash dedupe, blind SNR, Laplacian sharpness, "
            "clean heuristics."
        ),
    )
    p.add_argument(
        "--input",
        type=Path,
        help="CSV / XLSX / JSON / JSONL with image sources (http(s), file://, local path). Use .xlsx for Excel.",
    )
    p.add_argument(
        "--source-field",
        default="url",
        help="CSV column or JSON key for image source (default: url)",
    )
    p.add_argument(
        "--url-field",
        default=None,
        help="Deprecated alias of --source-field",
    )
    p.add_argument("--out", type=Path, help="Output JSONL path")
    p.add_argument(
        "--phash-threshold",
        type=int,
        default=10,
        help="Max Hamming distance to merge near-duplicates",
    )
    p.add_argument("--workers", type=int, default=8, help="Parallel download threads")
    p.add_argument(
        "--clean-params",
        type=str,
        default="",
        help='JSON overrides for clean thresholds, e.g. {"min_sharpness":40}',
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
            url_field=args.url_field,
        )
        summary_path = args.out.with_suffix(".summary.json")
        full = json.loads(summary_path.read_text(encoding="utf-8"))
        print(json.dumps(full, ensure_ascii=False, indent=2))
        return

    p.print_help()


if __name__ == "__main__":
    main()
