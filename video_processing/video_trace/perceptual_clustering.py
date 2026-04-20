"""Perceptual-hash clustering for videos (union-find)."""

from __future__ import annotations


def cluster_indices_phash(
    phashes: list[str | None],
    threshold: int,
    hamming_fn,
) -> list[int]:
    """Cluster row indices by hash distance threshold."""
    n = len(phashes)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        if phashes[i] is None:
            continue
        for j in range(i + 1, n):
            if phashes[j] is None:
                continue
            if hamming_fn(phashes[i], phashes[j]) <= threshold:
                union(i, j)

    roots = [find(i) for i in range(n)]
    canon: dict[int, int] = {}
    out: list[int] = []
    next_id = 0
    for r in roots:
        if r not in canon:
            canon[r] = next_id
            next_id += 1
        out.append(canon[r])
    return out


def count_unique_clusters(cluster_of_index: list[int]) -> int:
    """Count unique cluster ids."""
    return len(set(cluster_of_index))
