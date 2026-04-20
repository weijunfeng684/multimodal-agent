"""Batch URL dataset: load file, fetch images concurrently, write JSONL + summary."""

from __future__ import annotations

import csv
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, urlparse

import requests

from luma_trace.perceptual_clustering import cluster_indices_phash, count_unique_clusters
from luma_trace.per_image_metrics import ImageMetricsResult, analyze_image_bytes, hamming


DEFAULT_HEADERS = {
    "User-Agent": "LumaTrace/1.0 (dataset QA)",
    "Accept": "image/*,*/*;q=0.8",
}


@dataclass
class DatasetSummary:
    """Whole-dataset aggregates after processing.

    U: unique pHash clusters.
    N_clean: rows with is_clean True.
    """

    total_records: int
    successfully_loaded: int
    U: int
    N_clean: int
    phash_threshold: int
    clean_params: dict[str, Any] = field(default_factory=dict)


def fetch_url(
    url: str,
    timeout: float,
    max_bytes: int,
    session: requests.Session,
) -> tuple[bytes | None, str | None]:
    """Stream download with size cap; returns (bytes, None) or (None, error)."""
    try:
        r = session.get(url, timeout=timeout, stream=True, headers=DEFAULT_HEADERS)
        r.raise_for_status()
        chunks: list[bytes] = []
        total = 0
        for chunk in r.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                return None, f"response larger than max_bytes={max_bytes}"
            chunks.append(chunk)
        return b"".join(chunks), None
    except Exception as e:
        return None, str(e)


def fetch_image_source(
    source: str,
    timeout: float,
    max_bytes: int,
    session: requests.Session,
) -> tuple[bytes | None, str | None]:
    """Load image bytes from http(s) URL, file:// URL, or local filesystem path."""
    s = source.strip()
    parsed = urlparse(s)
    scheme = parsed.scheme.lower()

    if scheme in ("http", "https"):
        return fetch_url(s, timeout, max_bytes, session)

    if scheme == "file":
        local_path = Path(unquote(parsed.path))
    elif scheme == "":
        local_path = Path(s)
    else:
        return None, f"unsupported source scheme: {scheme}"

    try:
        if not local_path.exists():
            return None, f"local file not found: {local_path}"
        if not local_path.is_file():
            return None, f"local path is not a file: {local_path}"
        size = local_path.stat().st_size
        if size > max_bytes:
            return None, f"local file larger than max_bytes={max_bytes}"
        return local_path.read_bytes(), None
    except Exception as e:
        return None, str(e)


def load_urls_from_xlsx(path: Path, column: str) -> list[str]:
    """Read URL column from the active sheet of an .xlsx workbook (header row required).

    Uses read-only mode for lower memory on large sheets.
    """
    from openpyxl import load_workbook

    wb = load_workbook(filename=path, read_only=True, data_only=True)
    try:
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        header_row = next(it, None)
        if not header_row:
            return []
        headers = [str(h).strip() if h is not None else "" for h in header_row]
        if column not in headers:
            raise ValueError(f"Column {column!r} not in XLSX header row: {headers}")
        col_idx = headers.index(column)
        out: list[str] = []
        for row in it:
            if not row or col_idx >= len(row):
                continue
            val = row[col_idx]
            if val is None:
                continue
            s = str(val).strip()
            if s:
                out.append(s)
        return out
    finally:
        wb.close()


def load_urls_from_csv(path: Path, column: str) -> list[str]:
    """Read URL column from CSV (utf-8-sig for Excel BOM)."""
    rows: list[str] = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if column not in (reader.fieldnames or []):
            raise ValueError(f"Column {column!r} not in CSV fields: {reader.fieldnames}")
        for row in reader:
            v = (row.get(column) or "").strip()
            if v:
                rows.append(v)
    return rows


def load_urls_from_json(path: Path, key: str) -> list[str]:
    """JSON array of strings or objects with URL key."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        out: list[str] = []
        for item in data:
            if isinstance(item, str):
                out.append(item.strip())
            elif isinstance(item, dict) and key in item:
                s = str(item[key]).strip()
                if s:
                    out.append(s)
        return out
    raise ValueError("JSON root must be a list of URLs or list of objects with url key")


def load_urls(path: Path, column_or_key: str) -> list[str]:
    """Dispatch by file suffix: .csv, .xlsx, .json, .jsonl.

    Legacy .xls is not supported; save as .xlsx or CSV in Excel.
    """
    suf = path.suffix.lower()
    if suf == ".csv":
        return load_urls_from_csv(path, column_or_key)
    if suf == ".xlsx":
        return load_urls_from_xlsx(path, column_or_key)
    if suf in (".json", ".jsonl"):
        if suf == ".jsonl":
            urls: list[str] = []
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict) and column_or_key in obj:
                    s = str(obj[column_or_key]).strip()
                    if s:
                        urls.append(s)
            return urls
        return load_urls_from_json(path, column_or_key)
    raise ValueError(f"Unsupported file type: {path}")


def process_dataset(
    sources: Iterable[str],
    *,
    phash_threshold: int = 10,
    max_workers: int = 8,
    request_timeout: float = 30.0,
    max_bytes: int = 25 * 1024 * 1024,
    clean_params: dict[str, Any] | None = None,
) -> tuple[list[ImageMetricsResult], DatasetSummary]:
    """Core pipeline: parallel source loading + per-image metrics + cluster stats."""
    clean_params = clean_params or {}
    source_list = list(sources)
    results: list[ImageMetricsResult | None] = [None] * len(source_list)

    def job(idx: int, source: str) -> tuple[int, ImageMetricsResult]:
        sess = requests.Session()
        data, err = fetch_image_source(source, request_timeout, max_bytes, sess)
        if data is None:
            return idx, ImageMetricsResult(source=source, ok=False, error=err or "download failed")
        return idx, analyze_image_bytes(source, data, clean_params)

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(job, i, s): i for i, s in enumerate(source_list)}
        for fut in as_completed(futs):
            idx, res = fut.result()
            results[idx] = res

    assert all(r is not None for r in results)
    typed: list[ImageMetricsResult] = results  # type: ignore[assignment]

    phashes = [r.phash for r in typed]
    clusters = cluster_indices_phash(phashes, phash_threshold, hamming)
    U = count_unique_clusters(clusters)

    N_clean = sum(1 for r in typed if r.is_clean)
    loaded = sum(1 for r in typed if r.ok)

    summary = DatasetSummary(
        total_records=len(typed),
        successfully_loaded=loaded,
        U=U,
        N_clean=N_clean,
        phash_threshold=phash_threshold,
        clean_params=dict(clean_params),
    )
    return typed, summary


def write_report_jsonl(
    path: Path,
    rows: list[ImageMetricsResult],
    clusters: list[int],
) -> None:
    """One JSON object per line (NDJSON)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r, c in zip(rows, clusters, strict=True):
            d = asdict(r)
            d["url"] = r.source
            d["cluster_id"] = c
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


def run_file(
    input_path: Path,
    source_field: str,
    out_path: Path,
    *,
    phash_threshold: int = 10,
    max_workers: int = 8,
    clean_params: dict[str, Any] | None = None,
    url_field: str | None = None,
) -> DatasetSummary:
    """End-to-end: read dataset file, process, write JSONL + *.summary.json.

    source_field is the recommended column/key name for image source values.
    url_field is kept for backward compatibility.
    """
    effective_field = source_field
    if url_field is not None:
        effective_field = url_field
    sources = load_urls(input_path, effective_field)
    rows, summary = process_dataset(
        sources,
        phash_threshold=phash_threshold,
        max_workers=max_workers,
        clean_params=clean_params,
    )
    phashes = [r.phash for r in rows]
    clusters = cluster_indices_phash(phashes, phash_threshold, hamming)
    write_report_jsonl(out_path, rows, clusters)
    summary_path = out_path.with_suffix(".summary.json")
    payload = asdict(summary)
    payload["input"] = str(input_path)
    payload["source_field_used"] = effective_field
    payload["per_record_report"] = str(out_path)
    payload["per_image"] = [
        {
            "source": r.source,
            "url": r.source,
            "ok": r.ok,
            "error": r.error,
            "cluster_id": c,
            "width": r.width,
            "height": r.height,
            "R_k": r.R_k,
            "SNR_dB": r.SNR_dB,
            "S_k": r.S_k,
            "is_clean": r.is_clean,
        }
        for r, c in zip(rows, clusters, strict=True)
    ]
    payload["note"] = (
        "Full per-row fields (phash, clean_flags, …) are in the JSONL at per_record_report; "
        "per_image is a short extract."
    )
    summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
