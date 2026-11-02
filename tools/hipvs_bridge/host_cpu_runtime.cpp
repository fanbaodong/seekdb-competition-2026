/* Startup policy for the fixed hipVS LLVM OpenMP runtime. No GPU work. */
#include "host_cpu_budget.h"
#include <cstring>

#ifndef SEEKDB_CUVS_HOST_RUNTIME_NO_AUTOINIT
// A strong reference intentionally requires the SAME LLVM libomp used by hipVS.
// Do not satisfy it with libgomp, a weak symbol, or a second runtime via dlopen.
extern "C" void kmp_set_defaults(const char *);
#endif

namespace seekdb_cuvs {
namespace {

bool valid_thread_list(const std::string &value)
{
  size_t begin = 0;
  do {
    const size_t end = value.find(',', begin);
    if (cpu_budget_detail::positive_limit(value.substr(begin, end - begin)) == 0)
      return false;
    if (end == std::string::npos) return true;
    begin = end + 1;
  } while (begin < value.size());
  return false;
}

template <class GetEnv, class SetEnv, class SetDefaults>
bool apply_host_cpu_policy(const HostCpuBudget &budget, GetEnv get, SetEnv set,
                           SetDefaults set_defaults)
{
  const char *automatic = get("OB_CUVS_HOST_THREADS_AUTO");
  if (automatic != nullptr && std::strcmp(automatic, "0") == 0) return true;

  const int threads = std::max(1, budget.threads);
  const char *existing = get("OMP_NUM_THREADS");
  const std::string old_threads = existing == nullptr ? "" : existing;
  const bool valid_threads = valid_thread_list(old_threads);
  const int explicit_threads = valid_threads
      ? cpu_budget_detail::positive_limit(old_threads, true) : 0;
  std::string defaults;
  auto append = [&](const char *key, const std::string &value) {
    if (!defaults.empty()) defaults += '|';
    defaults += key;
    defaults += '=';
    defaults += value;
  };
  bool ok = true;
  if (existing == nullptr || (valid_threads && explicit_threads > threads)) {
    // Preserve explicitly configured nested levels when capping the outer team.
    const size_t comma = old_threads.find(',');
    const std::string tail = comma == std::string::npos ? "" : old_threads.substr(comma);
    const std::string selected = std::to_string(threads) + tail;
    ok = set("OMP_NUM_THREADS", selected);
    append("OMP_NUM_THREADS", selected);
  } else if (valid_threads) {
    // Reapply the lower user choice through libomp as well: it may have already
    // read its environment before this shared library's startup constructor.
    append("OMP_NUM_THREADS", old_threads);
  }
  // Leave invalid/empty explicit settings to OpenMP's own diagnostics. In
  // particular, never put unvalidated user text into kmp_set_defaults' pipe-
  // separated mini-language.
  // KMP_LIBRARY takes precedence over OMP_WAIT_POLICY, while KMP_BLOCKTIME
  // deliberately customizes its wait interval. Preserve either explicit choice.
  if (get("OMP_WAIT_POLICY") == nullptr && get("KMP_LIBRARY") == nullptr &&
      get("KMP_BLOCKTIME") == nullptr) {
    const bool wait_ok = set("OMP_WAIT_POLICY", "PASSIVE");
    ok = ok && wait_ok;
    append("OMP_WAIT_POLICY", "PASSIVE");
    // PASSIVE changes future roots' global blocktime. This explicit setting also
    // updates the current root if libomp registered it before this constructor.
    append("KMP_BLOCKTIME", "0");
  }
  if (!defaults.empty()) set_defaults(defaults.c_str());
  return ok;
}

#ifndef SEEKDB_CUVS_HOST_RUNTIME_NO_AUTOINIT
// No namespace-scope C++ object or dependency on another translation unit's
// dynamic initialization. The loader invokes this function once at startup,
// after dependent DSOs (including libomp) have initialized. All C++ state below
// is local; libomp's public API handles an already initialized runtime and sets
// defaults inherited by hipVS' newly registered std::thread roots.
// This policy is process-wide. Do not call it repeatedly around builds or load
// the bridge late while other threads are running OpenMP. Existing unrelated
// roots are not retroactively reconfigured. Runtime startup must be tested with
// the actual fixed libomp; there is deliberately no alternate-runtime fallback.
__attribute__((constructor)) static void configure_host_cpu_runtime() noexcept
{
  try {
    const char *automatic = std::getenv("OB_CUVS_HOST_THREADS_AUTO");
    if (automatic != nullptr && std::strcmp(automatic, "0") == 0) return;
    const auto budget = host_cpu_budget();
    (void)apply_host_cpu_policy(budget,
        [](const char *key) { return std::getenv(key); },
        [](const char *key, const std::string &value) {
          return ::setenv(key, value.c_str(), 1) == 0;
        },
        [](const char *settings) { ::kmp_set_defaults(settings); });
  } catch (...) {
    // Resource tuning is optional: metadata/allocation failure must not prevent
    // the database from starting. No index or GPU initialization occurs here.
  }
}
#endif

}  // namespace
}  // namespace seekdb_cuvs
