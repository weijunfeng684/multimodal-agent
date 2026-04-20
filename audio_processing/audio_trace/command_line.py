"""CLI for AudioTrace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from audio_trace.dataset_pipeline import run_file


def main() -> None:
    p = argparse.ArgumentParser(
        prog="audiotrace",
        description=(
            "AudioTrace — audio dataset QA: SNR_dB, D_clip, P_sr, P_bd, P_br, U, N_clean."
        ),
    )
    p.add_argument("--input", type=Path, help="CSV / XLSX / JSON / JSONL with audio source field")
    p.add_argument("--source-field", default="url", help="Audio source field name, e.g. url or path")
    p.add_argument("--out", type=Path, help="Output JSONL path")
    p.add_argument("--workers", type=int, default=4, help="Parallel workers")
    p.add_argument(
        "--clean-params",
        type=str,
        default="",
        help='JSON overrides, e.g. {"task_keywords":["asr"],"min_snr_db":12.0}',
    )
    args = p.parse_args()
    clean_overrides = json.loads(args.clean_params) if args.clean_params.strip() else {}

    if args.input and args.out:
        run_file(
            args.input,
            args.source_field,
            args.out,
            max_workers=args.workers,
            clean_params=clean_overrides,
        )
        summary_path = args.out.with_suffix(".summary.json")
        print(summary_path.read_text(encoding="utf-8"))
        return

    p.print_help()


if __name__ == "__main__":
    main()
