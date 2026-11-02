#!/usr/bin/env python3
"""Generate 128d synthetic data (gaussian + clustered, 250k x 128) with exact
top-100 ground truth, mirroring cloud_bench.py's 256d generator. The eval's
SIFT250K is 128d, so the dim<=128 bridge branch must be validated separately.
Upload next to the bridge dir and run:  python3 make_data128.py
"""
import os
import sys
import json
from exact_ground_truth import exact_topk

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.abspath(os.environ.get("CUVS_BENCH_DIR") or HERE)
DATA = os.path.join(WORK, "data")
os.makedirs(DATA, exist_ok=True)

N, DIM, GT_NQ, GT_K = 250000, 128, 1000, 100

OUT = [("gauss128_base.fvecs", N * (4 + 4 * DIM)),
       ("clust128_base.fvecs", N * (4 + 4 * DIM)),
       ("query128.fvecs", GT_NQ * (4 + 4 * DIM)),
       ("gauss128_gt.ivecs", GT_NQ * (4 + 4 * GT_K)),
       ("clust128_gt.ivecs", GT_NQ * (4 + 4 * GT_K))]
META = os.path.join(DATA, 'truth128-v2.json')
EXPECTED = {'version': 2, 'ordering': 'distance_then_id', 'rows': N,
            'dim': DIM, 'queries': GT_NQ, 'topk': GT_K, 'seed': 1234}

if (os.path.isfile(META) and json.load(open(META)) == EXPECTED and
    all(os.path.isfile(os.path.join(DATA, f)) and
       os.path.getsize(os.path.join(DATA, f)) == sz for f, sz in OUT)):
    print("128d data + gt already present, nothing to do", flush=True)
    sys.exit(0)

import numpy as np

def write_fvecs(path, arr):
    with open(path, "wb") as f:
        for row in arr:
            f.write(np.int32(len(row)).tobytes())
            f.write(row.tobytes())

def write_ivecs(path, arr):
    with open(path, "wb") as f:
        for row in arr:
            f.write(np.int32(len(row)).tobytes())
            f.write(row.tobytes())

rng = np.random.default_rng(1234)
gauss = rng.standard_normal((N, DIM)).astype(np.float32)
ncent = 1000
centers = rng.uniform(-1.0, 1.0, size=(ncent, DIM)).astype(np.float32)
clust = np.empty((N, DIM), dtype=np.float32)
per = N // ncent
for i in range(ncent):
    lo = i * per
    hi = N if i == ncent - 1 else (i + 1) * per
    clust[lo:hi] = (centers[i]
                    + 0.35 * rng.standard_normal((hi - lo, DIM))).astype(np.float32)
query = rng.standard_normal((GT_NQ, DIM)).astype(np.float32)

write_fvecs(os.path.join(DATA, "gauss128_base.fvecs"), gauss)
write_fvecs(os.path.join(DATA, "clust128_base.fvecs"), clust)
write_fvecs(os.path.join(DATA, "query128.fvecs"), query)

print("computing ground truth (%d queries x top-%d)..." % (GT_NQ, GT_K), flush=True)
for name, arr in (("gauss128", gauss), ("clust128", clust)):
    gt = exact_topk(arr, query, GT_K)
    write_ivecs(os.path.join(DATA, name + "_gt.ivecs"), gt)
    print("  gt %s done" % name, flush=True)
with open(META, 'w') as stream:
    json.dump(EXPECTED, stream, sort_keys=True)
print("128d data ready", flush=True)
