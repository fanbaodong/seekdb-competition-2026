"""Distance-sorted exact references for local FP32 vector benchmarks.

This is test tooling, not part of the database or the GPU search implementation.
"""
import numpy as np


def exact_topk(base, queries, k=100, block_size=64):
    base64 = np.asarray(base, dtype=np.float64)
    queries64 = np.asarray(queries, dtype=np.float64)
    if (base64.ndim != 2 or queries64.ndim != 2 or
            base64.shape[1] != queries64.shape[1] or not 0 < k <= len(base64) or
            block_size < 1 or not np.isfinite(base64).all() or
            not np.isfinite(queries64).all()):
        raise ValueError('invalid vector shapes, k, block size or non-finite input')
    b2 = np.einsum('ij,ij->i', base64, base64)
    result = np.empty((len(queries64), k), dtype=np.int32)
    for start in range(0, len(queries64), block_size):
        qb = queries64[start:start + block_size]
        distances = b2[None, :] - 2.0 * (qb @ base64.T)
        distances += np.einsum('ij,ij->i', qb, qb)[:, None]
        for offset, row in enumerate(distances):
            threshold = np.partition(row, k - 1)[k - 1]
            # Include all boundary ties, then order by (distance, row ID).
            candidates = np.flatnonzero(row <= threshold)
            order = np.lexsort((candidates, row[candidates]))
            result[start + offset] = candidates[order[:k]]
    return result
