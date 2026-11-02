#!/usr/bin/env python3
"""Generate independent local synthetic FP32 data; never a Hidden250K proxy.

Produces only vectors and provenance metadata: no graph, known neighbor IDs,
GPU operations or assumed ground truth. Exact references are computed separately.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time


ROWS, QUERIES, DIM = 250000, 4096, 256


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True, help='new output directory, never overwritten')
    p.add_argument('--kind', choices=('gaussian', 'clustered'), required=True)
    p.add_argument('--seed', type=int, default=20261102)
    p.add_argument('--block-rows', type=int, default=2048, help='bounded generation block, at most 8192 rows')
    a = p.parse_args()
    if a.seed < 0 or not 1 <= a.block_rows <= 8192:
        p.error('seed must be nonnegative and block-rows must be in [1,8192]')
    a.output = a.output.resolve()
    return a


def main():
    a = arguments()
    # Import after argparse so --help has no third-party requirements.
    import numpy as np
    a.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    center_seed, base_seed, query_seed = np.random.SeedSequence(a.seed).spawn(3)
    centers = None
    if a.kind == 'clustered':
        centers = np.random.default_rng(center_seed).uniform(-1.0, 1.0, size=(1000, DIM)).astype(np.float32)
    metadata = {
        'scope': 'local synthetic data only; cannot replace or predict Hidden250K',
        'dataset_label': 'synthetic ' + a.kind + ' 256d',
        'kind': a.kind, 'seed': a.seed, 'rows': ROWS, 'queries': QUERIES, 'dim': DIM,
        'dtype': 'little-endian FP32', 'generation_block_rows': a.block_rows,
        'numpy_version': np.__version__, 'bit_generator': 'PCG64',
        'query_generation': 'independent SeedSequence child; fresh draws, never selected from base rows',
        'seed_spawn_keys': {'centers': list(center_seed.spawn_key), 'base': list(base_seed.spawn_key),
                            'queries': list(query_seed.spawn_key)},
        'distribution': ({'normal_mean': 0.0, 'normal_stddev': 1.0} if centers is None else
                         {'centers': 1000, 'center_uniform_range': [-1.0, 1.0],
                          'center_assignment': 'independent uniform choice per vector', 'noise_stddev': 0.35}),
        'created_utc': datetime.now(timezone.utc).isoformat(), 'files': {},
        'generator_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    for filename, count, seed in (('base.f32', ROWS, base_seed), ('queries.f32', QUERIES, query_seed)):
        rng = np.random.default_rng(seed)
        h = hashlib.sha256()
        path = a.output / filename
        with path.open('xb') as stream:
            for begin in range(0, count, a.block_rows):
                size = min(a.block_rows, count - begin)
                values = rng.standard_normal((size, DIM), dtype=np.float32)
                if centers is not None:
                    values *= np.float32(0.35)
                    values += centers[rng.integers(0, len(centers), size=size)]
                raw = values.astype('<f4', copy=False).tobytes(order='C')
                stream.write(raw)
                h.update(raw)
        expected_bytes = count * DIM * 4
        if path.stat().st_size != expected_bytes:
            raise RuntimeError(f'length mismatch for {filename}')
        metadata['files'][filename] = {'bytes': expected_bytes, 'sha256': h.hexdigest()}
        print(f'Generated {filename}: {count} x {DIM} FP32', file=sys.stderr, flush=True)
    metadata['elapsed_seconds'] = time.monotonic() - started
    (a.output / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(json.dumps(metadata, indent=2), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
