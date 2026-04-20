"""Batch video dataset pipeline: URL/local loading, metrics, report writing."""

from __future__ import annotations

import csv
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, urlparse

import requests

from video_trace.perceptual_clustering import cluster_indices_phash, count_unique_clusters
from video_trace.video_metrics import VideoMetricsResult, analyze_video_path, hamming

DEFAULT_HEADERS = {
    "User-Agent": "VideoTrace/1.0 (dataset QA)",
    "Accept": "*/*",
}


@dataclass
class DatasetSummary:
    """Dataset-level aggregate metrics."""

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
    max_retries: int = 3,
    retry_backoff_sec: float = 0.8,
) -> tuple[bytes | None, str | None]:
    """Download URL bytes with retry and size cap."""
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        try:
            r = session.get(url, timeout=timeout, stream=True, headers=DEFAULT_HEADERS)
            r.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in r.iter_content(chunk_size=262144):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    return None, f"response larger than max_bytes={max_bytes}"
                chunks.append(chunk)
            return b"".join(chunks), None
        except Exception as e:
            last_err = str(e)
            if attempt >= max_retries:
                break
            time.sleep(retry_backoff_sec * (2**attempt))
    return None, last_err or "download failed"


def load_sources_from_xlsx(path: Path, column: str) -> list[dict[str, Any]]:
    """Load records from XLSX by source column."""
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
        out: list[dict[str, Any]] = []
        for row in it:
            rec: dict[str, Any] = {}
            for i, k in enumerate(headers):
                rec[k] = row[i] if row and i < len(row) else None
            v = str(rec.get(column) or "").strip()
            if v:
                rec[column] = v
                out.append(rec)
        return out
    finally:
        wb.close()


def load_sources_from_csv(path: Path, column: str) -> list[dict[str, Any]]:
    """Load records from CSV by source column."""
    rows: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if column not in (reader.fieldnames or []):
            raise ValueError(f"Column {column!r} not in CSV fields: {reader.fieldnames}")
        for row in reader:
            v = str(row.get(column) or "").strip()
            if not v:
                continue
            row[column] = v
            rows.append(dict(row))
    return rows


def load_sources_from_json(path: Path, key: str) -> list[dict[str, Any]]:
    """Load records from JSON list."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        out: list[dict[str, Any]] = []
        for item in data:
            if isinstance(item, str):
                out.append({key: item.strip()})
            elif isinstance(item, dict):
                v = str(item.get(key) or "").strip()
                if v:
                    item[key] = v
                    out.append(dict(item))
        return out
    raise ValueError("JSON root must be a list")


def load_sources(path: Path, source_field: str) -> list[dict[str, Any]]:
    """Dispatch loader by file extension."""
    suf = path.suffix.lower()
    if suf == ".csv":
        return load_sources_from_csv(path, source_field)
    if suf == ".xlsx":
        return load_sources_from_xlsx(path, source_field)
    if suf in (".json", ".jsonl"):
        if suf == ".jsonl":
            out: list[dict[str, Any]] = []
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    v = str(obj.get(source_field) or "").strip()
                    if v:
                        obj[source_field] = v
                        out.append(obj)
            return out
        return load_sources_from_json(path, source_field)
    raise ValueError(f"Unsupported file type: {path}")


def _save_url_to_temp_file(
    source: str,
    timeout: float,
    max_bytes: int,
    max_retries: int,
    retry_backoff_sec: float,
) -> tuple[Path | None, str | None]:
    """Fetch remote video and save to a temp file."""
    sess = requests.Session()
    data, err = fetch_url(
        source,
        timeout,
        max_bytes,
        sess,
        max_retries=max_retries,
        retry_backoff_sec=retry_backoff_sec,
    )
    if data is None:
        return None, err or "download failed"
    suffix = Path(urlparse(source).path).suffix or ".mp4"
    f = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    f.write(data)
    f.flush()
    f.close()
    return Path(f.name), None


def _source_to_local_video(
    source: str,
    timeout: float,
    max_bytes: int,
    max_retries: int,
    retry_backoff_sec: float,
) -> tuple[Path | None, str | None, bool]:
    """Resolve source into a local playable path."""
    s = source.strip()
    parsed = urlparse(s)
    scheme = parsed.scheme.lower()
    if scheme in ("http", "https"):
        p, err = _save_url_to_temp_file(s, timeout, max_bytes, max_retries, retry_backoff_sec)
        return p, err, True
    if scheme == "file":
        p = Path(unquote(parsed.path))
    elif scheme == "":
        p = Path(s)
    else:
        return None, f"unsupported source scheme: {scheme}", False
    if not p.exists():
        return None, f"local file not found: {p}", False
    if not p.is_file():
        return None, f"local path is not a file: {p}", False
    if p.stat().st_size > max_bytes:
        return None, f"local file larger than max_bytes={max_bytes}", False
    return p, None, False


def process_dataset(
    records: Iterable[dict[str, Any]],
    *,
    source_field: str = "url",
    phash_threshold: int = 8,
    max_workers: int = 4,
    request_timeout: float = 60.0,
    max_bytes: int = 1024 * 1024 * 1024,
    clean_params: dict[str, Any] | None = None,
) -> tuple[list[VideoMetricsResult], DatasetSummary]:
    """End-to-end dataset processing in parallel."""
    clean_params = clean_params or {}
    url_max_retries = int(clean_params.get("url_max_retries", 3))
    url_retry_backoff_sec = float(clean_params.get("url_retry_backoff_sec", 0.8))
    recs = list(records)
    results: list[VideoMetricsResult | None] = [None] * len(recs)

    def job(idx: int, rec: dict[str, Any]) -> tuple[int, VideoMetricsResult]:
        source = str(rec.get(source_field) or "").strip()
        if not source:
            return idx, VideoMetricsResult(source="", ok=False, error=f"missing source_field={source_field}")
        local_path, err, is_temp = _source_to_local_video(
            source,
            request_timeout,
            max_bytes,
            url_max_retries,
            url_retry_backoff_sec,
        )
        if local_path is None:
            return idx, VideoMetricsResult(source=source, ok=False, error=err or "load failed", meta=rec)
        try:
            return idx, analyze_video_path(source, str(local_path), clean_params, meta=rec)
        finally:
            if is_temp:
                try:
                    local_path.unlink(missing_ok=True)
                except Exception:
                    pass

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(job, i, r): i for i, r in enumerate(recs)}
        for fut in as_completed(futs):
            idx, res = fut.result()
            results[idx] = res

    typed: list[VideoMetricsResult] = [r for r in results if r is not None]
    vhashes = [r.video_phash for r in typed]
    clusters = cluster_indices_phash(vhashes, phash_threshold, hamming)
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


def write_report_jsonl(path: Path, rows: list[VideoMetricsResult], clusters: list[int]) -> None:
    """Write one JSON object per line."""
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
    phash_threshold: int = 8,
    max_workers: int = 4,
    clean_params: dict[str, Any] | None = None,
) -> DatasetSummary:
    """File-based entrypoint: load -> process -> write reports."""
    records = load_sources(input_path, source_field)
    rows, summary = process_dataset(
        records,
        source_field=source_field,
        phash_threshold=phash_threshold,
        max_workers=max_workers,
        clean_params=clean_params,
    )
    hashes = [r.video_phash for r in rows]
    clusters = cluster_indices_phash(hashes, phash_threshold, hamming)
    write_report_jsonl(out_path, rows, clusters)
    summary_path = out_path.with_suffix(".summary.json")
    payload = asdict(summary)
    payload["input"] = str(input_path)
    payload["source_field_used"] = source_field
    payload["per_record_report"] = str(out_path)
    payload["per_video"] = [
        {
            "source": r.source,
            "url": r.source,
            "ok": r.ok,
            "error": r.error,
            "cluster_id": c,
            "R_k": r.R_k,
            "resolution": [r.width, r.height],
            "FPS_k": r.FPS_k,
            "S_k": r.S_k,
            "dynamic_range": r.dynamic_range,
            "is_clean": r.is_clean,
        }
        for r, c in zip(rows, clusters, strict=True)
    ]
    summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
