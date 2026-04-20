# AudioTrace (audio processing)

Audio dataset quality assessment with URL and local source support.

## Features

- Batch load from `CSV` / `XLSX` / `JSON` / `JSONL` source lists.
- Remote URL download and local file path ingestion.
- Per-audio metrics and dataset-level summary output.

## Metrics

Per-audio fields (`per_audio`):

- `SNR_dB`: signal-to-noise ratio estimate.
- `D_clip`: clipping ratio, `N_clip / N`.
- `f_s`: sample rate in Hz.
- `b`: bit depth (if resolvable).
- `BR`: bitrate in bit/s using file bits over duration.
- `is_clean`: clean record decision under practical QA rules.

Dataset summary fields:

- `total_records`
- `successfully_loaded`
- `U` (unique records after signature dedup)
- `N_clean` (count of clean records)

## Usage

```bash
cd audio_processing
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
.venv/bin/python main.py --input your_dataset.csv --source-field source --out your_report.jsonl --workers 1
```

Optional overrides:

```bash
.venv/bin/python main.py --input your_dataset.csv --source-field source --out your_report.jsonl \
  --clean-params '{"clip_threshold":0.9,"min_snr_db":10.0}'
```

## Output files

- `*.jsonl`: one record per line.
- `*.summary.json`: dataset summary with `per_audio` details.

## Notes

- For many lossy compressed formats, bit depth may be unavailable (`b = null`).
- Current bitrate (`BR`) follows a stable, user-facing engineering definition.
