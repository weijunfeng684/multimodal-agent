# LumaTrace

LumaTrace is a small Python toolkit for backend teams: follow each image source through your dataset and measure **resolution (R_k)**, **near-duplicate uniqueness (U)** via **pHash**, **blind SNR (SNR_dB)**, **sharpness (S_k)**, and a heuristic **clean row count (N_clean)**.

**Inputs:** CSV, Excel (`.xlsx`), JSON, or JSONL with a source column whose values may be **http(s) URLs**, **`file://` URLs**, or **local file paths**.

**Outputs:** JSONL plus a summary JSON file (or call `process_dataset` in memory).

**CLI:** `lumatrace` (or `python -m luma_trace`).

> Not a compliance classifier. “Clean” is a heuristic QA label only.

## Module layout

| File | Role |
|------|------|
| `luma_trace/__init__.py` | Package exports and version |
| `luma_trace/__main__.py` | `python -m luma_trace` entry |
| `luma_trace/per_image_metrics.py` | Single-image metrics |
| `luma_trace/perceptual_clustering.py` | pHash Hamming clustering (union–find) → **U** |
| `luma_trace/dataset_pipeline.py` | Loaders, fetch, batch run, NDJSON + summary |
| `luma_trace/command_line.py` | Argparse CLI (`lumatrace`) |
| `main.py` | Dev launcher from package root |
| `pyproject.toml` | Build and dependencies |
| `requirements.txt` | Pip requirements mirror |

## KPIs

| # | Symbol | Meaning | Where |
|---|--------|---------|--------|
| 1 | **R_k** | Total pixels per image | `*.jsonl` → `R_k`; `summary` → `per_image[].R_k` |
| 2 | **U** | Unique pHash clusters | `summary` top-level `U` |
| 3 | **SNR_dB** | Blind SNR (dB) | `*.jsonl` → `SNR_dB`; `per_image[].SNR_dB` |
| 4 | **S_k** | Laplacian sharpness | `*.jsonl` → `S_k`; `per_image[].S_k` |
| 5 | **N_clean** | Rows passing clean heuristics | `summary` → `N_clean`; per-row `is_clean` |

## Install

```bash
cd image_processing
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Python API

```python
from pathlib import Path
from luma_trace import run_file, process_dataset, load_urls

run_file(Path("dataset.csv"), "source", Path("report.jsonl"), phash_threshold=10, max_workers=8)

urls = load_urls(Path("dataset.xlsx"), "source")
rows, summary = process_dataset(urls, phash_threshold=10, max_workers=8)
```

The `source` column (or your chosen field) may mix:

- `https://example.com/a.jpg`
- `file:///data/images/a.png`
- `/data/images/a.webp` or `./images/a.tiff`

Output uses `source` as the primary field and keeps `url` as a backward-compatible alias.

## CLI

```bash
lumatrace --input dataset.xlsx --source-field source --out report.jsonl --workers 8
python -m luma_trace --input dataset.csv --source-field source --out report.jsonl
python main.py --input dataset.csv --source-field source --out report.jsonl
```

`--url-field` still works as a backward-compatible alias; prefer `--source-field`.

Supported image formats depend on Pillow/OpenCV decoders (common: JPEG, PNG, WebP, BMP, TIFF, GIF — GIF frame behavior follows decoder defaults).

## Migration

Earlier iterations used the package name `image_url_processor` and the script `imgproc`. Replace imports with `luma_trace` and the CLI with **`lumatrace`**.

## License

Attach your organization’s license when distributing externally.
