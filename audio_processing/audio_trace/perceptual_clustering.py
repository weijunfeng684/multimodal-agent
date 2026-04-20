"""Audio fingerprint clustering utilities."""

from __future__ import annotations


def cluster_indices_exact(signatures: list[str | None]) -> list[int]:
    """Cluster rows by exact signature equality."""
    cluster_of_index: list[int] = []
    signature_to_cluster: dict[str | None, int] = {}
    next_cluster_id = 0
    for sig in signatures:
        if sig not in signature_to_cluster:
            signature_to_cluster[sig] = next_cluster_id
            next_cluster_id += 1
        cluster_of_index.append(signature_to_cluster[sig])
    return cluster_of_index


def count_unique_clusters(cluster_of_index: list[int]) -> int:
    """Count unique clusters."""
    return len(set(cluster_of_index))
