/* GPU regression: alternating shapes, fresh queries, rejection and concurrency. */
#include "seekdb_cuvs_bridge.h"
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <limits>
#include <random>
#include <thread>
#include <vector>

namespace {
constexpr long N = 2048, D = 32, Q = 37;

bool check(void *h, const std::vector<float> &base, const float *queries, long nq, long k)
{
  std::vector<unsigned> ids(nq * k, std::numeric_limits<unsigned>::max());
  std::vector<float> distances(nq * k, -1.0f);
  if (seekdb_cuvs_search(h, queries, nq, k, ids.data(), distances.data()) != 0) return false;
  long hits = 0;
  for (long q = 0; q < nq; ++q) {
    std::vector<std::pair<double, unsigned>> exact;
    for (unsigned row = 0; row < N; ++row) {
      double d = 0;
      for (long c = 0; c < D; ++c) {
        const double delta = double(base[row * D + c]) - queries[q * D + c];
        d += delta * delta;
      }
      exact.emplace_back(d, row);
    }
    std::partial_sort(exact.begin(), exact.begin() + k, exact.end());
    std::vector<unsigned> seen;
    for (long j = 0; j < k; ++j) {
      const unsigned id = ids[q * k + j];
      if (id >= N || std::find(seen.begin(), seen.end(), id) != seen.end()) return false;
      seen.push_back(id);
      double actual = 0;
      for (long c = 0; c < D; ++c) {
        const double delta = double(base[id * D + c]) - queries[q * D + c];
        actual += delta * delta;
      }
      if (!std::isfinite(distances[q * k + j]) ||
          std::abs(actual - distances[q * k + j]) > 1e-4 * (1 + actual)) return false;
      for (long t = 0; t < k; ++t) if (exact[t].second == id) { ++hits; break; }
    }
  }
  return double(hits) / (nq * k) >= 0.95;
}

bool exercise(void *h, const std::vector<float> &base, const std::vector<float> &query)
{
  // Both nq and topk grow/shrink; new inputs must overwrite previous contents.
  for (auto shape : {std::make_pair(1L, 10L), {Q, 100L}, {7L, 10L}, {1L, 100L}, {Q, 10L}}) {
    if (!check(h, base, query.data(), shape.first, shape.second)) return false;
  }
  unsigned id = 17;
  float distance = -1;
  if (seekdb_cuvs_search(h, nullptr, 1, 1, &id, &distance) == 0 ||
      seekdb_cuvs_search(h, query.data(), 0, 1, &id, &distance) == 0 ||
      seekdb_cuvs_search(h, query.data(), -1, 1, &id, &distance) == 0 ||
      seekdb_cuvs_search(h, query.data(), 1, N + 1, &id, &distance) == 0 ||
      seekdb_cuvs_search(h, query.data(), std::numeric_limits<long>::max(), 100, &id, &distance) == 0 ||
      id != 17 || distance != -1) return false;
  // Invalid calls must not poison the workspace or leave its lock held.
  if (!check(h, base, query.data() + D, 7, 100)) return false;
  std::atomic<bool> ok{true};
  std::vector<std::thread> threads;
  for (int t = 0; t < 3; ++t) {
    threads.emplace_back([&, t] {
      for (int i = 0; i < 4; ++i) {
        if (!check(h, base, query.data() + (t * 4 + i) * D, 1, i % 2 ? 10 : 100)) ok = false;
      }
    });
  }
  for (auto &thread : threads) thread.join();
  return ok.load();
}
} // namespace

int main()
{
  std::mt19937 rng(19327);
  std::uniform_real_distribution<float> draw(-2, 2);
  std::vector<float> base(N * D), queries(Q * D);
  for (auto &x : base) x = draw(rng);
  for (auto &x : queries) x = draw(rng);
  if (seekdb_cuvs_build(nullptr, N, D) || seekdb_cuvs_build(base.data(), 0, D) ||
      seekdb_cuvs_build(base.data(), N, 0) ||
      seekdb_cuvs_build(base.data(), std::numeric_limits<long>::max(), D)) return 1;
  void *built = seekdb_cuvs_build(base.data(), N, D);
  if (!built) return 1;
  bool ok = exercise(built, base, queries);
  const long degree = seekdb_cuvs_get_graph(built, nullptr, N);
  if (degree <= 0) { seekdb_cuvs_free(built); return 1; }
  std::vector<uint32_t> graph(N * degree);
  if (seekdb_cuvs_get_graph(built, graph.data(), N) != degree) ok = false;
  void *loaded = seekdb_cuvs_load(graph.data(), N, degree, base.data(), D);
  if (!loaded || !exercise(loaded, base, queries)) ok = false;
  seekdb_cuvs_free(loaded);
  seekdb_cuvs_free(built);
  std::puts(ok ? "search workspace PASS" : "search workspace FAIL");
  return ok ? 0 : 1;
}
