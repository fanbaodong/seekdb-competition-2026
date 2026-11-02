/* GPU CAGRA build/search benchmark + recall checker for the seekdb hipVS bridge.
 *
 * Reads BIGANN-style .fvecs/.ivecs files or raw row-major f32 binary via flags,
 * builds a CAGRA index with the bridge (params come from the same env knobs the
 * server uses, e.g. OB_CUVS_CFG_PRESET=baseline), and reports:
 *   - build wall time
 *   - batched search wall time and QPS at nq queries
 *   - single-query loop time (matches the eval's per-row SQL load shape)
 *   - Recall@10 / Recall@100 against ground truth
 *   - snapshot round-trip (get_graph -> load) time and result identity
 *
 * Usage:
 *   bench_cagra --base base.fvecs --query query.fvecs --gt gt.ivecs [--nq 4096]
 *   bench_cagra --base base.bin --n 250000 --dim 256 \
 *               --query query.bin --nq 4096 --gt gt.ivecs
 */
#include "seekdb_cuvs_bridge.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unordered_set>
#include <utility>
#include <vector>

struct Options {
  std::string base_path, query_path, gt_path;
  long n = 0, dim = 0, nq = 0, gt_k = 0;
  long topk = 0; // default: independent Top-10 and Top-100 searches
  long bench_nq = 0; // default: min(4096, available queries)
  bool snapshot = true;
};

static void usage(const char *prog)
{
  std::fprintf(stderr,
    "usage: %s --base BASE --query QUERY --gt GT [--n N --dim D --nq NQ]\n"
    "             [--gt-k K] [--topk K] [--bench-nq N] [--no-snapshot]\n"
    "  BASE/QUERY/GT: .fvecs/.ivecs (BIGANN) or raw f32 (needs --n/--dim/--nq)\n"
    "  GT rows: sorted nearest IDs; default tests Top-10 and Top-100 independently\n"
    "  --topk K tests only K; --bench-nq cannot exceed the available query rows\n",
    prog);
}

static bool read_fvecs(const std::string &path, std::vector<float> &data,
                       long &n, long &dim)
{
  FILE *f = std::fopen(path.c_str(), "rb");
  if (!f) { std::fprintf(stderr, "cannot open %s\n", path.c_str()); return false; }
  data.clear();
  long total_dim = 0, rows = 0;
  while (!std::feof(f)) {
    int32_t d = 0;
    size_t header_bytes = std::fread(&d, 1, 4, f);
    if (header_bytes == 0 && std::feof(f)) break;
    if (header_bytes != 4) { std::fclose(f); return false; }
    if (d <= 0) { std::fclose(f); std::fprintf(stderr, "bad fvecs dim %d\n", d); return false; }
    std::vector<float> row(d);
    if (std::fread(row.data(), 4, d, f) != (size_t)d) {
      std::fclose(f); return false;
    }
    if (rows == 0) { dim = d; total_dim = d; }
    else if (d != dim) { std::fclose(f); std::fprintf(stderr, "ragged fvecs\n"); return false; }
    else { total_dim += d; }
    data.insert(data.end(), row.begin(), row.end());
    ++rows;
  }
  std::fclose(f);
  n = rows;
  return rows > 0 && data.size() == (size_t)total_dim;
}

static bool read_ivecs(const std::string &path, std::vector<uint32_t> &data,
                       long &n, long &k)
{
  FILE *f = std::fopen(path.c_str(), "rb");
  if (!f) { std::fprintf(stderr, "cannot open %s\n", path.c_str()); return false; }
  data.clear();
  long rows = 0, total_k = 0;
  while (!std::feof(f)) {
    int32_t kk = 0;
    size_t header_bytes = std::fread(&kk, 1, 4, f);
    if (header_bytes == 0 && std::feof(f)) break;
    if (header_bytes != 4) { std::fclose(f); return false; }
    if (kk <= 0) { std::fclose(f); std::fprintf(stderr, "bad ivecs k %d\n", kk); return false; }
    std::vector<int32_t> row(kk);
    if (std::fread(row.data(), 4, kk, f) != (size_t)kk) {
      std::fclose(f); return false;
    }
    if (rows == 0) { k = kk; total_k = kk; }
    else if (kk != k) { std::fclose(f); std::fprintf(stderr, "ragged ivecs\n"); return false; }
    else { total_k += kk; }
    data.insert(data.end(), row.begin(), row.end());
    ++rows;
  }
  std::fclose(f);
  n = rows;
  return rows > 0 && data.size() == (size_t)total_k;
}

static bool read_raw(const std::string &path, std::vector<float> &data, long n, long dim)
{
  FILE *f = std::fopen(path.c_str(), "rb");
  if (!f) { std::fprintf(stderr, "cannot open %s\n", path.c_str()); return false; }
  data.resize((size_t)n * dim);
  size_t got = std::fread(data.data(), 4, (size_t)n * dim, f);
  std::fclose(f);
  if (got != (size_t)n * dim) { std::fprintf(stderr, "short raw file %s\n", path.c_str()); return false; }
  return true;
}

static bool validate_truth(const std::vector<float> &base,
                           const std::vector<float> &query,
                           const std::vector<uint32_t> &gt,
                           long n, long dim, long nq, long gt_k)
{
  for (float value : base) if (!std::isfinite(value)) return false;
  for (float value : query) if (!std::isfinite(value)) return false;
  for (long q = 0; q < nq; ++q) {
    std::unordered_set<uint32_t> unique;
    double previous = -1.0;
    for (long j = 0; j < gt_k; ++j) {
      uint32_t id = gt[q * gt_k + j];
      if (id >= static_cast<uint64_t>(n) || !unique.insert(id).second) return false;
      double distance = 0.0;
      for (long d = 0; d < dim; ++d) {
        double diff = static_cast<double>(base[static_cast<size_t>(id) * dim + d])
                    - static_cast<double>(query[q * dim + d]);
        distance += diff * diff;
      }
      if (previous > distance + 1e-10 * std::max(1.0, distance)) {
        std::fprintf(stderr, "ground truth is not distance-sorted at query %ld rank %ld\n", q, j);
        return false;
      }
      previous = distance;
    }
  }
  return true;
}

static bool recall_at_k(const std::vector<unsigned> &ids,
                        const std::vector<uint32_t> &gt,
                        long n, long nq, long k, long gt_k, double &recall)
{
  long hits = 0;
  for (long q = 0; q < nq; ++q) {
    std::unordered_set<unsigned> unique;
    for (long j = 0; j < k; ++j) {
      unsigned id = ids[q * k + j];
      if (id >= static_cast<uint64_t>(n) || !unique.insert(id).second) {
        std::fprintf(stderr, "invalid or duplicate search ID at query %ld rank %ld\n", q, j);
        return false;
      }
      for (long g = 0; g < k; ++g) {
        if (gt[q * gt_k + g] == id) { ++hits; break; }
      }
    }
  }
  recall = static_cast<double>(hits) / (nq * k);
  return true;
}

static double now_s()
{
  return std::chrono::duration<double>(
           std::chrono::steady_clock::now().time_since_epoch()).count();
}

int main(int argc, char **argv)
{
  Options o;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> const char * {
      if (i + 1 >= argc) { usage(argv[0]); std::exit(2); }
      return argv[++i];
    };
    if (a == "--base") o.base_path = next();
    else if (a == "--query") o.query_path = next();
    else if (a == "--gt") o.gt_path = next();
    else if (a == "--n") o.n = std::atol(next());
    else if (a == "--dim") o.dim = std::atol(next());
    else if (a == "--nq") o.nq = std::atol(next());
    else if (a == "--gt-k") o.gt_k = std::atol(next());
    else if (a == "--topk") o.topk = std::atol(next());
    else if (a == "--bench-nq") o.bench_nq = std::atol(next());
    else if (a == "--no-snapshot") o.snapshot = false;
    else if (a == "-h" || a == "--help") { usage(argv[0]); return 0; }
    else { usage(argv[0]); return 2; }
  }
  if (o.base_path.empty() || o.query_path.empty() || o.gt_path.empty()) { usage(argv[0]); return 2; }

  std::vector<float> base, query;
  std::vector<uint32_t> gt;
  long base_n = o.n, base_dim = o.dim, query_n = o.nq, gt_n = 0, gt_k = o.gt_k;

  bool is_fvecs = o.base_path.size() >= 6 && o.base_path.compare(o.base_path.size() - 6, 6, ".fvecs") == 0;
  bool is_ivecs = o.gt_path.size() >= 6 && o.gt_path.compare(o.gt_path.size() - 6, 6, ".ivecs") == 0;
  if (is_fvecs) {
    if (!read_fvecs(o.base_path, base, base_n, base_dim)) return 1;
    long query_dim = 0;
    if (!read_fvecs(o.query_path, query, query_n, query_dim)) return 1;
    if (base_dim <= 0 || query_dim != base_dim) {
      std::fprintf(stderr, "query dimension differs from base\n"); return 1;
    }
  } else {
    if (base_n <= 0 || base_dim <= 0 || query_n <= 0) {
      std::fprintf(stderr, "raw input requires --n --dim --nq\n");
      return 2;
    }
    if (!read_raw(o.base_path, base, base_n, base_dim)) return 1;
    if (!read_raw(o.query_path, query, query_n, base_dim)) return 1;
  }
  if (is_ivecs) {
    if (!read_ivecs(o.gt_path, gt, gt_n, gt_k)) return 1;
  } else {
    if (gt_k <= 0) { std::fprintf(stderr, "raw gt requires --gt-k\n"); return 2; }
    FILE *f = std::fopen(o.gt_path.c_str(), "rb");
    if (!f) { std::fprintf(stderr, "cannot open %s\n", o.gt_path.c_str()); return 1; }
    gt.resize((size_t)query_n * gt_k);
    if (std::fread(gt.data(), 4, gt.size(), f) != gt.size()) { std::fclose(f); return 1; }
    std::fclose(f);
    gt_n = query_n;
  }
  if (gt_n < query_n) { std::fprintf(stderr, "gt rows %ld < nq %ld\n", gt_n, query_n); return 1; }
  if (o.bench_nq == 0) o.bench_nq = std::min(4096L, query_n);
  if (o.bench_nq < 1 || o.bench_nq > query_n || o.topk < 0) {
    std::fprintf(stderr, "invalid bench-nq/topk or insufficient query rows\n"); return 2;
  }
  std::vector<long> topks = o.topk ? std::vector<long>{o.topk} : std::vector<long>{10, 100};
  if (topks.back() > gt_k || topks.back() > base_n) {
    std::fprintf(stderr, "insufficient base or ground-truth neighbors\n"); return 1;
  }
  if (!validate_truth(base, query, gt, base_n, base_dim, o.bench_nq, gt_k)) {
    std::fprintf(stderr, "ground truth or input validation failed\n"); return 1;
  }

  std::printf("== dataset: n=%ld dim=%ld nq=%ld gt_k=%ld topk=%ld bench_nq=%ld\n",
              base_n, base_dim, query_n, gt_k, o.topk, o.bench_nq);

  double t0 = now_s();
  void *handle = seekdb_cuvs_build(base.data(), base_n, base_dim);
  double build_s = now_s() - t0;
  if (!handle) { std::fprintf(stderr, "build failed\n"); return 1; }
  std::printf("== build: %.3f s\n", build_s);

  const long first_k = topks.front();
  std::vector<unsigned> first_ids(first_k);
  std::vector<float> first_dist(first_k);
  if (seekdb_cuvs_search(handle, query.data(), 1, first_k, first_ids.data(), first_dist.data()) != 0) {
    std::fprintf(stderr, "first query failed\n"); seekdb_cuvs_free(handle); return 1;
  }
  const double build_first_s = now_s() - t0;
  double first_recall = 0.0;
  if (!recall_at_k(first_ids, gt, base_n, 1, first_k, gt_k, first_recall)) {
    seekdb_cuvs_free(handle); return 1;
  }
  std::printf("== bridge build plus first query: %.6f s (not SQL DDL timing)\n", build_first_s);

  long degree = seekdb_cuvs_get_graph(handle, nullptr, base_n);
  std::printf("== graph degree: %ld\n", degree);

  if (o.snapshot && degree > 0) {
    std::vector<uint32_t> graph((size_t)base_n * degree);
    double t1 = now_s();
    if (seekdb_cuvs_get_graph(handle, graph.data(), base_n) != degree) return 1;
    double d2h_s = now_s() - t1;
    t1 = now_s();
    void *loaded = seekdb_cuvs_load(graph.data(), base_n, degree, base.data(), base_dim);
    double load_s = now_s() - t1;
    if (!loaded) { std::fprintf(stderr, "snapshot load failed\n"); return 1; }
    std::printf("== snapshot: graph=%zu bytes, d2h %.3f s, load %.3f s\n",
                graph.size() * 4, d2h_s, load_s);
    std::vector<unsigned> loaded_ids(first_k);
    if (seekdb_cuvs_search(loaded, query.data(), 1, first_k, loaded_ids.data(), nullptr) != 0 ||
        loaded_ids != first_ids) {
      std::fprintf(stderr, "snapshot result identity check failed\n");
      seekdb_cuvs_free(loaded); seekdb_cuvs_free(handle); return 1;
    }
    std::printf("SNAPSHOT {\"graph_bytes\":%zu,\"copy_seconds\":%.9f,\"load_seconds\":%.9f,"
                "\"first_query_ids_equal\":true}\n", graph.size() * 4, d2h_s, load_s);
    seekdb_cuvs_free(loaded);
  }

  double legacy_batch10 = -1, legacy_batch100 = -1, legacy_loop10 = -1, legacy_loop100 = -1;
  for (long k : topks) {
    std::vector<unsigned> ids(static_cast<size_t>(o.bench_nq) * k);
    std::vector<float> dist(ids.size());
    double t1 = now_s();
    if (seekdb_cuvs_search(handle, query.data(), o.bench_nq, k, ids.data(), dist.data()) != 0) {
      std::fprintf(stderr, "batch search failed at k=%ld\n", k); seekdb_cuvs_free(handle); return 1;
    }
    double batch_s = now_s() - t1, batch_recall = 0.0;
    if (!recall_at_k(ids, gt, base_n, o.bench_nq, k, gt_k, batch_recall)) {
      seekdb_cuvs_free(handle); return 1;
    }
    std::vector<unsigned> ids_batch = ids;
    t1 = now_s();
    for (long q = 0; q < o.bench_nq; ++q) {
      if (seekdb_cuvs_search(handle, query.data() + q * base_dim, 1, k,
                             ids.data() + q * k, dist.data() + q * k) != 0) {
        std::fprintf(stderr, "single search failed at k=%ld query=%ld\n", k, q);
        seekdb_cuvs_free(handle); return 1;
      }
    }
    double loop_s = now_s() - t1, loop_recall = 0.0;
    if (!recall_at_k(ids, gt, base_n, o.bench_nq, k, gt_k, loop_recall)) {
      seekdb_cuvs_free(handle); return 1;
    }
    long diff_rows = 0, diff_els = 0;
    for (long q = 0; q < o.bench_nq; ++q) {
      bool any = false;
      for (long j = 0; j < k; ++j) {
        if (ids[q * k + j] != ids_batch[q * k + j]) { ++diff_els; any = true; }
      }
      if (any) ++diff_rows;
    }
    std::printf("== top%ld: batch %.6f s %.3f QPS recall %.6f; single %.6f s %.3f QPS recall %.6f\n",
                k, batch_s, o.bench_nq / batch_s, batch_recall,
                loop_s, o.bench_nq / loop_s, loop_recall);
    std::printf("METRIC {\"topk\":%ld,\"nq\":%ld,\"build_s\":%.9f,\"build_first_query_s\":%.9f,\"batch_seconds\":%.9f,"
                "\"batch_qps\":%.9f,\"batch_recall\":%.9f,\"single_seconds\":%.9f,"
                "\"single_qps\":%.9f,\"single_recall\":%.9f,\"batch_loop_differing_rows\":%ld,"
                "\"batch_loop_differing_ids\":%ld}\n",
                k, o.bench_nq, build_s, build_first_s, batch_s, o.bench_nq / batch_s, batch_recall,
                loop_s, o.bench_nq / loop_s, loop_recall, diff_rows, diff_els);
    if (k == 10) { legacy_batch10 = batch_recall; legacy_loop10 = loop_recall; }
    if (k == 100) {
      legacy_batch100 = batch_recall; legacy_loop100 = loop_recall;
      // Compatibility with the existing sweep scripts: this QPS is Top-100.
      std::printf("== single-query loop: nq=%ld %.3f s -> %.1f QPS (Top-100 per-row shape)\n",
                  o.bench_nq, loop_s, o.bench_nq / loop_s);
    }
  }
  if (legacy_batch10 >= 0 && legacy_batch100 >= 0) {
    std::printf("== batch recall@10: %.4f  recall@100: %.4f\n", legacy_batch10, legacy_batch100);
    std::printf("== loop recall@10: %.4f  recall@100: %.4f\n", legacy_loop10, legacy_loop100);
  }

  seekdb_cuvs_free(handle);
  return 0;
}
