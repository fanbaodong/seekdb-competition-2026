"""CPU-only tests of benchmark validation, never GPU performance evidence.

Run: python3 tools/hipvs_bridge/test_bench_tooling.py
Requires NumPy and g++; a temporary exact-search stub tests only the harness.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from exact_ground_truth import exact_topk


HERE = Path(__file__).resolve().parent
STUB = r'''
#include "seekdb_cuvs_bridge.h"
#include <algorithm>
#include <cstdlib>
#include <utility>
#include <vector>
struct Data { std::vector<float> v; long n, d; };
extern "C" void *seekdb_cuvs_build(const float *p, long n, long d) {
  return new Data{std::vector<float>(p,p+n*d),n,d};
}
extern "C" void seekdb_cuvs_free(void *p) { delete static_cast<Data *>(p); }
extern "C" long seekdb_cuvs_get_graph(void *, uint32_t *, long) { return -1; }
extern "C" void *seekdb_cuvs_load(const uint32_t *,long,long,const float *,long) { return nullptr; }
extern "C" int seekdb_cuvs_search(void *p,const float *q,long nq,long k,unsigned *ids,float *dist) {
  auto &x = *static_cast<Data *>(p);
  for (long i=0;i<nq;++i) {
    std::vector<std::pair<double,unsigned>> a;
    for (long j=0;j<x.n;++j) {
      double sum=0;
      for(long d=0;d<x.d;++d) { double diff=double(q[i*x.d+d])-x.v[j*x.d+d]; sum+=diff*diff; }
      a.emplace_back(sum,static_cast<unsigned>(j));
    }
    std::sort(a.begin(),a.end());
    // Deliberately make only true Top-10 searches imperfect. Deriving R10
    // from a Top-100 result would incorrectly report 1.0 in this test.
    long offset = k==10 && std::getenv("STUB_TOP10_SHIFT") ? 1 : 0;
    for(long j=0;j<k;++j) {
      ids[i*k+j]=a[j+offset].second; if(dist) dist[i*k+j]=float(a[j+offset].first);
    }
    if(std::getenv("STUB_DUPLICATE")) ids[i*k+1]=ids[i*k];
  }
  return 0;
}
'''


def write_vecs(path, values, kind):
    values = np.asarray(values, dtype=kind)
    with open(path, 'wb') as out:
        for row in values:
            out.write(np.int32(len(row)).tobytes())
            out.write(row.tobytes())


class GroundTruthTests(unittest.TestCase):
    def test_exact_sorted_topk_and_ties(self):
        rng = np.random.default_rng(12)
        base = rng.normal(size=(257, 7)).astype(np.float32)
        base[13] = base[12]
        query = np.vstack((base[12], rng.normal(size=(3, 7)))).astype(np.float32)
        actual = exact_topk(base, query, k=100, block_size=2)
        expected = np.argsort(np.sum((base.astype(float)[None] - query.astype(float)[:, None])**2,
                                     axis=2), axis=1, kind='stable')[:, :100]
        np.testing.assert_array_equal(actual, expected)
        self.assertEqual(actual[0, 0], 12)
        self.assertEqual(actual[0, 1], 13)

    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError):
            exact_topk([[float('nan')]], [[0]], 1)


class BenchmarkHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = os.environ.get('CXX', 'g++')
        if not shutil.which(compiler):
            raise RuntimeError('g++ is required for the CPU-only harness tests')
        cls.temp = tempfile.TemporaryDirectory(prefix='cuvs-bench-tooling-')
        cls.root = Path(cls.temp.name)
        stub = cls.root / 'stub.cpp'
        stub.write_text(STUB)
        cls.binary = cls.root / ('bench.exe' if os.name == 'nt' else 'bench')
        subprocess.run([compiler, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-static-libgcc', '-static-libstdc++', '-I', str(HERE),
                        str(HERE / 'bench_cagra.cpp'), str(stub), '-o', str(cls.binary)], check=True)
        rng = np.random.default_rng(71)
        cls.base = rng.normal(size=(150, 4)).astype(np.float32)
        cls.query = rng.normal(size=(3, 4)).astype(np.float32)
        cls.truth = exact_topk(cls.base, cls.query, 100)
        write_vecs(cls.root / 'base.fvecs', cls.base, np.float32)
        write_vecs(cls.root / 'query.fvecs', cls.query, np.float32)
        write_vecs(cls.root / 'gt.ivecs', cls.truth, np.int32)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_bench(self, extra=(), env_extra=None, gt='gt.ivecs', query='query.fvecs'):
        env = os.environ.copy()
        for name in ('STUB_TOP10_SHIFT', 'STUB_DUPLICATE'):
            env.pop(name, None)
        env.update(env_extra or {})
        return subprocess.run([str(self.binary), '--base', str(self.root / 'base.fvecs'),
                               '--query', str(self.root / query), '--gt', str(self.root / gt),
                               '--no-snapshot', *extra], env=env, text=True, capture_output=True)

    def test_independent_top10_and_top100(self):
        run = self.run_bench(env_extra={'STUB_TOP10_SHIFT': '1'})
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = [json.loads(line[7:]) for line in run.stdout.splitlines() if line.startswith('METRIC ')]
        self.assertEqual([r['topk'] for r in rows], [10, 100])
        self.assertEqual([r['single_recall'] for r in rows], [0.9, 1.0])
        self.assertTrue(all(r['nq'] == 3 for r in rows))

    def test_top10_only_is_safe(self):
        run = self.run_bench(['--topk', '10'])
        self.assertEqual(run.returncode, 0, run.stderr)
        rows = [json.loads(line[7:]) for line in run.stdout.splitlines() if line.startswith('METRIC ')]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['single_recall'], 1.0)

    def test_query_overrun_rejected(self):
        run = self.run_bench(['--bench-nq', '4'])
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('insufficient query rows', run.stderr)

    def test_unsorted_truth_rejected(self):
        invalid = self.truth.copy()
        invalid[:, [0, 99]] = invalid[:, [99, 0]]
        write_vecs(self.root / 'unsorted.ivecs', invalid, np.int32)
        run = self.run_bench(gt='unsorted.ivecs')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('not distance-sorted', run.stderr)

    def test_duplicate_ids_rejected(self):
        run = self.run_bench(env_extra={'STUB_DUPLICATE': '1'})
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('duplicate search ID', run.stderr)

    def test_truncated_row_rejected(self):
        path = self.root / 'truncated.fvecs'
        path.write_bytes((self.root / 'query.fvecs').read_bytes()[:-1])
        self.assertNotEqual(self.run_bench(query=path.name).returncode, 0)

    def test_query_dimension_mismatch_rejected(self):
        path = self.root / 'wrongdim.fvecs'
        write_vecs(path, self.query[:, :3], np.float32)
        self.assertNotEqual(self.run_bench(query=path.name).returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
