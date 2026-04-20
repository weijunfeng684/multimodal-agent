# Multimodal Agent

Work in progress. The target system is a multimodal agent: natural-language task in, multimodal assets (image, audio, video, and whatever we add later) processed, structured result out. None of that orchestration lives in this repo yet. What you get today is three standalone codebases (image and video are installable packages; audio is `requirements.txt` + `main.py`) that batch over tabular manifests (CSV / XLSX / JSON / JSONL), pull URL or local sources, and emit JSONL plus a summary JSON—dataset QA metrics, dedupe-style clustering where implemented, and heuristic “clean” flags. That is the current scope.

Image, audio, and video are each incomplete relative to “everything you might want to do with that modality.” The code paths here are built around measurement and screening, not full coverage of decoding edge cases, semantic tasks, editing, generation, streaming, or product workflows. No other modality ships here.

Field names, CLI flags, and metric definitions live in the per-package READMEs; do not rely on this file for integration details.

## Repository layout

```
Multimodal Agent/
├── image_processing/     LumaTrace — image KPIs, pHash clustering
├── video_processing/     VideoTrace — sampled-frame video metrics, clustering
└── audio_processing/     AudioTrace — SNR, clipping, rate/bit depth/bitrate heuristics
```

| Directory | How to run (see README inside) |
|-----------|--------------------------------|
| [image_processing](image_processing/README.md) | `lumatrace`, `python -m luma_trace`, or `main.py` |
| [video_processing](video_processing/README.md) | `videotrace`, `python -m video_trace`, or `main.py` |
| [audio_processing](audio_processing/README.md) | `main.py` |

Each tree has its own venv and dependency file. Install from inside that directory so imports and paths stay sane.

## If you are wiring an agent on top

Treat each package as a callable tool: fixed JSON shape, stderr/stdout discipline, timeouts and retries at the caller. Planner, NLU, memory, and any hosted API are out of scope for this tree. When you add a wrapper, version the tool and thread run id + modality through your logs; it makes regressions easier to chase.

## Setup

Clone, `cd` into one of the three directories above, create a venv, follow the local README for `pip install -e .` or `pip install -r requirements.txt`, run against a small manifest and diff the JSONL/summary output before you depend on it.

## Maintenance

APIs and summaries will move as we extend coverage. If you change behavior, update the package README and an example command in the same commit.

Last updated: 2026-04-20.
