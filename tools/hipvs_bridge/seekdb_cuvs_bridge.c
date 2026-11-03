/* seekdb <-> hipVS bridge: plain-C CAGRA kNN; all cuVS/ROCm deps live here. */
#include "seekdb_cuvs_bridge.h"
#include "device_graph.h"
#include <cuvs/core/c_api.h>
#include <cuvs/neighbors/cagra.h>
#include <dlpack/dlpack.h>
#ifdef __HIP_PLATFORM_AMD__
#include <cuvs/cuda_runtime.h>
#else
#include <cuda_runtime.h>
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <pthread.h>
#include <limits.h>

typedef struct {
  cuvsResources_t        res;
  cuvsCagraIndexParams_t ip;
  cuvsCagraIndex_t       idx;
  long n, dim;
  int  graph_degree;
  pthread_mutex_t search_mutex;
  float *query_workspace;
  unsigned *id_workspace;
  float *distance_workspace;
  size_t query_bytes, id_bytes, distance_bytes;
  cuvsCagraSearchParams_t search_params;
} sk_cuvs_index;

static sk_cuvs_index *sk_index_alloc(void)
{
  sk_cuvs_index *h = (sk_cuvs_index *)calloc(1, sizeof(*h));
  if (h && pthread_mutex_init(&h->search_mutex, NULL) != 0) {
    free(h);
    h = NULL;
  }
  return h;
}

static void sk_index_free_host(sk_cuvs_index *h)
{
  pthread_mutex_destroy(&h->search_mutex);
  free(h);
}

/* Retain only workspace, never queries or their results as a cache. Each call
 * copies and searches its complete input. The handle lock also protects the
 * fixed library's resource/stream from simultaneous searches on that handle.
 * Allocate before releasing the old block, so a failed growth can be retried.
 */
static int sk_reserve(sk_cuvs_index *h, void **buffer, size_t *capacity, size_t bytes)
{
  if (bytes <= *capacity) return 0;
  void *replacement = NULL;
  if (cuvsRMMAlloc(h->res, &replacement, bytes) != CUVS_SUCCESS) return 1;
  if (*buffer && cuvsRMMFree(h->res, *buffer, *capacity) != CUVS_SUCCESS) {
    cuvsRMMFree(h->res, replacement, bytes);
    return 1;
  }
  *buffer = replacement;
  *capacity = bytes;
  return 0;
}

/* Keep a larger final graph while reducing NN-Descent's intermediate work.
 * AUTO lets the fixed hipVS library select a search kernel for the actual
 * query batch. In particular, a single SQL query need not use SINGLE_CTA.
 * On gfx1100, MULTI_CTA supports at most eight CTAs per query, so retain the
 * itopk/search-width limits of 512/8. The baseline preset restores only the
 * V5 graph/search parameters; it is not a frozen-baseline binary. */
typedef struct {
  size_t   graph_degree;
  size_t   intermediate_degree;
  size_t   niter;
  size_t   search_width;
  size_t   itopk_min;
  size_t   itopk_mult;
  uint32_t num_random_samplings;
  enum cuvsCagraSearchAlgo search_algo;
} sk_cuvs_cfg;

static long sk_env_l(const char *name, long dflt)
{
  const char *v = getenv(name);
  if (!v || !*v) return dflt;
  char *end = NULL;
  long x = strtol(v, &end, 10);
  return (end && *end == '\0' && x > 0) ? x : dflt;
}

static sk_cuvs_cfg sk_cfg(void)
{
  sk_cuvs_cfg c;
  const char *preset = getenv("OB_CUVS_CFG_PRESET");
  if (preset != NULL && strcmp(preset, "baseline") == 0) {
    c.graph_degree = 128;
    c.intermediate_degree = 256;
    c.niter = 100;
    c.search_width = 4;
    c.itopk_min = 512;
    c.itopk_mult = 4;
    c.num_random_samplings = 1;
    c.search_algo = SINGLE_CTA;
  } else {
    c.graph_degree = 192;
    c.intermediate_degree = 192;
    c.niter = 8;
    c.search_width = 8;
    c.itopk_min = 512;
    c.itopk_mult = 4;
    c.num_random_samplings = 128;
    c.search_algo = AUTO;
  }
  c.graph_degree         = (size_t)sk_env_l("OB_CUVS_GRAPH_DEGREE", (long)c.graph_degree);
  c.intermediate_degree  = (size_t)sk_env_l("OB_CUVS_INTERMEDIATE_DEGREE", (long)c.intermediate_degree);
  c.niter                = (size_t)sk_env_l("OB_CUVS_NNDESCENT_NITER", (long)c.niter);
  c.search_width         = (size_t)sk_env_l("OB_CUVS_SEARCH_WIDTH", (long)c.search_width);
  c.itopk_min            = (size_t)sk_env_l("OB_CUVS_ITOPK_MIN", (long)c.itopk_min);
  c.itopk_mult           = (size_t)sk_env_l("OB_CUVS_ITOPK_MULT", (long)c.itopk_mult);
  c.num_random_samplings = (uint32_t)sk_env_l("OB_CUVS_NUM_RANDOM_SAMPLINGS",
                                              (long)c.num_random_samplings);
  if (c.intermediate_degree < c.graph_degree) c.intermediate_degree = c.graph_degree;
  return c;
}

/* Keep NN-Descent as the production default. These alternatives select only
 * graph builders provided by the fixed hipVS library; search is unchanged. */
static int sk_build_algo(enum cuvsCagraGraphBuildAlgo *algo, const char **name)
{
  const char *value = getenv("OB_CUVS_BUILD_ALGO");
  if (value == NULL || *value == '\0' || strcmp(value, "nn_descent") == 0) {
    *algo = NN_DESCENT;
    *name = "nn_descent";
  } else if (strcmp(value, "iterative") == 0) {
    *algo = ITERATIVE_CAGRA_SEARCH;
    *name = "iterative";
  } else if (strcmp(value, "ivf_pq") == 0) {
    *algo = IVF_PQ;
    *name = "ivf_pq";
  } else {
    fprintf(stderr, "[seekdb_cuvs] invalid OB_CUVS_BUILD_ALGO; "
                    "expected nn_descent, iterative, or ivf_pq\n");
    return 1;
  }
  return 0;
}

static double sk_monotonic_seconds(void)
{
  struct timespec ts;
  if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0.0;
  return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void sk_trace_build_stage(int enabled, const char *stage,
                                double started, cuvsError_t result)
{
  if (enabled) {
    fprintf(stderr, "[seekdb_cuvs] build_stage=%s wall_ms=%.3f status=%s\n",
            stage, (sk_monotonic_seconds() - started) * 1000.0,
            result == CUVS_SUCCESS ? "ok" : "error");
  }
}

static void sk_make_tensor(DLManagedTensor *t, void *data, int device_type,
                           int code, int bits, const long *shape)
{
  memset(t, 0, sizeof(*t));
  t->dl_tensor.data = data;
  t->dl_tensor.device.device_type = device_type;
  t->dl_tensor.device.device_id = 0;
  t->dl_tensor.ndim = 2;
  t->dl_tensor.dtype.code = code;
  t->dl_tensor.dtype.bits = bits;
  t->dl_tensor.dtype.lanes = 1;
  t->dl_tensor.shape = (int64_t *)shape;
  t->dl_tensor.strides = NULL;
  t->dl_tensor.byte_offset = 0;
}

void* seekdb_cuvs_build(const float* base, long n, long dim)
{
  if (!base || n <= 0 || (unsigned long)n >= UINT_MAX || dim <= 0 || dim > INT_MAX ||
      (size_t)n > SIZE_MAX / sizeof(float) / (size_t)dim) return NULL;
  enum cuvsCagraGraphBuildAlgo algo;
  const char *algo_name = NULL;
  if (sk_build_algo(&algo, &algo_name) != 0) return NULL;
  const char *trace_value = getenv("OB_CUVS_BUILD_TRACE");
  const int trace = trace_value != NULL && strcmp(trace_value, "1") == 0;
  sk_cuvs_cfg cfg = sk_cfg();
  const char *device_graph = getenv("OB_CUVS_DEVICE_GRAPH");
  const char *preset = getenv("OB_CUVS_CFG_PRESET");
  const int use_device_graph = device_graph != NULL
      ? strcmp(device_graph, "1") == 0
      : !(preset != NULL && strcmp(preset, "baseline") == 0);
  double started = 0.0;
  cuvsError_t result;
  if (trace) {
    fprintf(stderr, "[seekdb_cuvs] build_config algo=%s n=%ld dim=%ld "
                    "graph_degree=%zu intermediate_degree=%zu nn_descent_niter=%zu\n",
            algo_name, n, dim, cfg.graph_degree, cfg.intermediate_degree,
            algo == NN_DESCENT ? cfg.niter : (size_t)0);
  }
  sk_cuvs_index* h = sk_index_alloc();
  if (!h) return NULL;
  started = trace ? sk_monotonic_seconds() : 0.0;
  result = cuvsResourcesCreate(&h->res);
  sk_trace_build_stage(trace, "resources_create", started, result);
  if (result != CUVS_SUCCESS) { sk_index_free_host(h); return NULL; }

  DLManagedTensor dset;
  long ds[2] = {n, dim};
  sk_make_tensor(&dset, (void*)base, kDLCPU, kDLFloat, 32, ds);

  started = trace ? sk_monotonic_seconds() : 0.0;
  result = cuvsCagraIndexParamsCreate(&h->ip);
  sk_trace_build_stage(trace, "index_params_create", started, result);
  if (result != CUVS_SUCCESS) goto fail_res;
  {
    h->ip->build_algo = algo;
    h->ip->graph_degree = cfg.graph_degree;
    h->ip->intermediate_graph_degree = cfg.intermediate_degree;
    h->ip->nn_descent_niter = cfg.niter;
    h->graph_degree = (int)cfg.graph_degree;
  }
  started = trace ? sk_monotonic_seconds() : 0.0;
  result = cuvsCagraIndexCreate(&h->idx);
  sk_trace_build_stage(trace, "index_create", started, result);
  if (result != CUVS_SUCCESS) goto fail_ip;
  started = trace ? sk_monotonic_seconds() : 0.0;
  if (use_device_graph && algo == NN_DESCENT &&
      cfg.graph_degree >= 32 && cfg.graph_degree <= 256 &&
      cfg.intermediate_degree <= 256 && n > (long)cfg.intermediate_degree) {
    result = sk_build_device_graph(h->res, &dset, h->idx, cfg.graph_degree,
                                   cfg.intermediate_degree, cfg.niter);
  } else {
    result = cuvsCagraBuild(h->res, h->ip, &dset, h->idx);
  }
  /* This is API-call wall time, not an event-based GPU kernel measurement. */
  sk_trace_build_stage(trace, "cagra_build", started, result);
  if (result != CUVS_SUCCESS) goto fail_idx;
  h->n = n; h->dim = dim;
  return h;

fail_idx: cuvsCagraIndexDestroy(h->idx);
fail_ip:  cuvsCagraIndexParamsDestroy(h->ip);
fail_res: cuvsResourcesDestroy(h->res); sk_index_free_host(h);
  fprintf(stderr, "[seekdb_cuvs] build failed: %s\n", cuvsGetLastErrorText());
  return NULL;
}

int seekdb_cuvs_search(void* handle, const float* query, long nq, long topk,
                       unsigned int* out_ids, float* out_dist)
{
  sk_cuvs_index* h = (sk_cuvs_index*)handle;
  if (!h || !query || !out_ids || nq <= 0 || topk <= 0 || topk > h->n ||
      h->dim <= 0 || (size_t)nq > SIZE_MAX / sizeof(float) / (size_t)h->dim ||
      (size_t)nq > SIZE_MAX / sizeof(unsigned) / (size_t)topk ||
      (size_t)nq > SIZE_MAX / sizeof(float) / (size_t)topk) return 1;
  if (pthread_mutex_lock(&h->search_mutex) != 0) return 1;
  int rc = 0;
  const size_t query_bytes = sizeof(float) * (size_t)nq * (size_t)h->dim;
  const size_t id_bytes = sizeof(unsigned) * (size_t)nq * (size_t)topk;
  const size_t distance_bytes = sizeof(float) * (size_t)nq * (size_t)topk;
  if (sk_reserve(h, (void **)&h->query_workspace, &h->query_bytes, query_bytes)) { rc=10; goto done; }
  if (sk_reserve(h, (void **)&h->id_workspace, &h->id_bytes, id_bytes)) { rc=11; goto done; }
  if (sk_reserve(h, (void **)&h->distance_workspace, &h->distance_bytes, distance_bytes)) { rc=12; goto done; }
  if (cudaMemcpy(h->query_workspace, query, query_bytes, cudaMemcpyDefault) != cudaSuccess) { rc=13; goto done; }
  {
    DLManagedTensor qt, nt, dt;
    long qs[2]={nq,h->dim}, nsh[2]={nq,topk}, dsh[2]={nq,topk};
    sk_make_tensor(&qt, h->query_workspace, kDLCUDA, kDLFloat, 32, qs);
    nt = qt; nt.dl_tensor.data = h->id_workspace; nt.dl_tensor.dtype.code = kDLUInt; nt.dl_tensor.shape = nsh;
    dt = qt; dt.dl_tensor.data = h->distance_workspace; dt.dl_tensor.dtype.code = kDLFloat; dt.dl_tensor.shape = dsh;
    if (!h->search_params && cuvsCagraSearchParamsCreate(&h->search_params) != CUVS_SUCCESS) { rc=14; goto done; }
    cuvsCagraSearchParams_t sp = h->search_params;
    {
      sk_cuvs_cfg cfg = sk_cfg();
      size_t itopk = (size_t)topk * cfg.itopk_mult;
      if (itopk < cfg.itopk_min) itopk = cfg.itopk_min;
      /* gfx1100: >8 CTAs per query throws in hipVS' MULTI_CTA kernel */
      if (itopk > 512) itopk = 512;
      if (cfg.search_width > 8) cfg.search_width = 8;
      /* Reset for every shape; a previous large request must not alter the
       * parameters of a later small request. The fixed API default is 64. */
      sp->itopk_size = itopk < 64 ? 64 : itopk;
      sp->search_width = cfg.search_width;
      sp->num_random_samplings = cfg.num_random_samplings;
      sp->algo = cfg.search_algo;
      sp->min_iterations = 0;
      sp->max_iterations = 0;
    }
    cuvsFilter f; f.type=NO_FILTER; f.addr=(uintptr_t)0;
    if (cuvsCagraSearch(h->res, sp, h->idx, &qt, &nt, &dt, f) != CUVS_SUCCESS) { rc=15; goto done; }
    if (cuvsStreamSync(h->res) != CUVS_SUCCESS) { rc=18; goto done; }
    if (cudaMemcpy(out_ids, h->id_workspace, id_bytes, cudaMemcpyDefault) != cudaSuccess) { rc=16; goto done; }
    if (out_dist && cudaMemcpy(out_dist, h->distance_workspace, distance_bytes, cudaMemcpyDefault) != cudaSuccess) { rc=17; goto done; }
  }
done:
  /* A failed asynchronous call may have queued work on the resource stream.
   * Synchronize before another caller is allowed to reuse its buffers. */
  if (rc) cuvsStreamSync(h->res);
  pthread_mutex_unlock(&h->search_mutex);
  if (rc) fprintf(stderr, "[seekdb_cuvs] search rc=%d: %s\n", rc, cuvsGetLastErrorText());
  return rc;
}

void seekdb_cuvs_free(void* handle)
{
  sk_cuvs_index* h = (sk_cuvs_index*)handle;
  if (!h) return;
  if (h->search_params) cuvsCagraSearchParamsDestroy(h->search_params);
  if (h->distance_workspace) cuvsRMMFree(h->res, h->distance_workspace, h->distance_bytes);
  if (h->id_workspace) cuvsRMMFree(h->res, h->id_workspace, h->id_bytes);
  if (h->query_workspace) cuvsRMMFree(h->res, h->query_workspace, h->query_bytes);
  cuvsCagraIndexDestroy(h->idx);
  cuvsCagraIndexParamsDestroy(h->ip);
  cuvsResourcesDestroy(h->res);
  sk_index_free_host(h);
}

long seekdb_cuvs_get_graph(void* handle, uint32_t* host_graph, long n)
{
  sk_cuvs_index* h = (sk_cuvs_index*)handle;
  if (!h || n != h->n) return -1;
  DLManagedTensor g;
  memset(&g, 0, sizeof(g));
  if (cuvsCagraIndexGetGraph(h->idx, &g) != CUVS_SUCCESS) return -1;
  long degree = -1;
  if (g.dl_tensor.data != NULL && g.dl_tensor.ndim == 2 &&
      g.dl_tensor.shape[0] == n && g.dl_tensor.shape[1] > 0 &&
      g.dl_tensor.dtype.code == kDLUInt && g.dl_tensor.dtype.bits == 32 &&
      (g.dl_tensor.strides == NULL ||
       (g.dl_tensor.strides[1] == 1 && g.dl_tensor.strides[0] == g.dl_tensor.shape[1]))) {
    degree = (long)g.dl_tensor.shape[1];
    h->graph_degree = (int)degree;
    if (host_graph != NULL &&
        cudaMemcpy(host_graph, g.dl_tensor.data,
                   sizeof(uint32_t) * (size_t)n * (size_t)degree,
                   cudaMemcpyDeviceToHost) != cudaSuccess) {
      degree = -1;
    }
  }
  if (g.deleter) g.deleter(&g);
  return degree;
}

void* seekdb_cuvs_load(const uint32_t* graph, long n, long degree,
                       const float* vecs, long dim)
{
  if (!graph || !vecs || n <= 0 || dim <= 0 || degree <= 0) return NULL;
  sk_cuvs_index* h = sk_index_alloc();
  if (!h) return NULL;
  if (cuvsResourcesCreate(&h->res) != CUVS_SUCCESS) { sk_index_free_host(h); return NULL; }
  if (cuvsCagraIndexParamsCreate(&h->ip) != CUVS_SUCCESS) goto fail_res;
  if (cuvsCagraIndexCreate(&h->idx) != CUVS_SUCCESS) goto fail_ip;
  {
    /* Host tensors: IndexFromArgs copies graph+dataset to the device and owns
     * the copies, so the caller may release its buffers right after. */
    DLManagedTensor gt, dt;
    long gs[2] = {n, degree}, ds[2] = {n, dim};
    sk_make_tensor(&gt, (void*)graph, kDLCPU, kDLUInt, 32, gs);
    sk_make_tensor(&dt, (void*)vecs, kDLCPU, kDLFloat, 32, ds);
    if (cuvsCagraIndexFromArgs(h->res, L2Expanded, &gt, &dt, h->idx) != CUVS_SUCCESS) {
      goto fail_idx;
    }
  }
  h->n = n; h->dim = dim; h->graph_degree = (int)degree;
  return h;

fail_idx: cuvsCagraIndexDestroy(h->idx);
fail_ip:  cuvsCagraIndexParamsDestroy(h->ip);
fail_res: cuvsResourcesDestroy(h->res);
  fprintf(stderr, "[seekdb_cuvs] load failed: %s\n", cuvsGetLastErrorText());
  sk_index_free_host(h);
  return NULL;
}

int seekdb_cuvs_cagra_knn(const float* base, long n, long dim,
                          const float* query, long nq, long topk,
                          unsigned int* out_ids)
{
  void* h = seekdb_cuvs_build(base, n, dim);
  if (!h) return 10;
  int rc = seekdb_cuvs_search(h, query, nq, topk, out_ids, NULL);
  seekdb_cuvs_free(h);
  return rc;
}
