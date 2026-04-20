# VideoTrace

VideoTrace is a sibling toolkit to LumaTrace for **video dataset QA**.

**Sources:** `http(s)` URLs, `file://` URLs, or local paths listed in CSV / XLSX / JSON / JSONL.

**Core outputs:**

- `R_k`: pixels per video (`width * height`)
- `U`: unique videos after perceptual-hash clustering
- `FPS_k`: frame rate
- `S_k`: sharpness (median Laplacian variance over sampled frames)
- `dynamic_range`: median over frames of intra-frame brightness `P95 - P5`
- `N_clean`: count of “clean” records (plus per-row `is_clean`)

## Install

```bash
cd video_processing
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Run

```bash
videotrace --input video_dataset.xlsx --source-field url --out video_report.jsonl --workers 4
python -m video_trace --input video_dataset.csv --source-field source --out video_report.jsonl
python main.py --input video_dataset.json --source-field url --out video_report.jsonl
```

Optional threshold overrides:

```bash
videotrace --input video_dataset.json --source-field url --out video_report.jsonl \
  --clean-params '{"sample_frames":32,"task_keywords":["car","traffic"]}'
```

**Outputs:**

- `video_report.jsonl`: per-video detail
- `video_report.summary.json`: aggregates and short per-video extract
