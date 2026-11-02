// Default: offline policy unit tests, no OpenMP dependency.
// Real-runtime probe: use the target clang++ -fopenmp and define
// SEEKDB_CUVS_RUNTIME_STARTUP_PROBE. Also define
// SEEKDB_CUVS_RUNTIME_PREINIT_PROBE to force libomp initialization BEFORE the
// bridge constructor, checking the case plain setenv cannot reliably handle.
#ifndef SEEKDB_CUVS_RUNTIME_STARTUP_PROBE
#define SEEKDB_CUVS_HOST_RUNTIME_NO_AUTOINIT
#elif defined(SEEKDB_CUVS_RUNTIME_PREINIT_PROBE)
extern "C" int omp_get_max_threads(void);
static int preinit_threads; // Constant zero initialization, before constructors.
__attribute__((constructor(101))) static void initialize_openmp_first()
{
  preinit_threads = omp_get_max_threads();
}
#endif
#include "host_cpu_runtime.cpp"
#include <cassert>
#include <iostream>
#include <map>
#include <thread>
#ifdef SEEKDB_CUVS_RUNTIME_STARTUP_PROBE
#ifndef _OPENMP
#error "The real startup probe must be compiled with the target LLVM OpenMP runtime"
#endif
#include <omp.h>
extern "C" int kmp_get_blocktime(void);
#endif

#ifndef SEEKDB_CUVS_RUNTIME_STARTUP_PROBE
using Env = std::map<std::string, std::string>;

static bool apply(Env &env, int threads, std::string &defaults, bool write_ok = true)
{
  seekdb_cuvs::HostCpuBudget budget;
  budget.threads = threads;
  defaults.clear();
  return seekdb_cuvs::apply_host_cpu_policy(budget,
      [&](const char *key) -> const char * {
        auto it = env.find(key);
        return it == env.end() ? nullptr : it->second.c_str();
      },
      [&](const char *key, const std::string &value) {
        if (write_ok) env[key] = value;
        return write_ok;
      },
      [&](const char *settings) { defaults = settings; });
}

int main()
{
  Env env;
  std::string defaults;
  assert(apply(env, 16, defaults));
  assert(env.at("OMP_NUM_THREADS") == "16" && env.at("OMP_WAIT_POLICY") == "PASSIVE");
  assert(defaults == "OMP_NUM_THREADS=16|OMP_WAIT_POLICY=PASSIVE|KMP_BLOCKTIME=0");
  env = {{"OMP_NUM_THREADS", "4"}};
  assert(apply(env, 16, defaults) && env.at("OMP_NUM_THREADS") == "4");
  assert(defaults == "OMP_NUM_THREADS=4|OMP_WAIT_POLICY=PASSIVE|KMP_BLOCKTIME=0");
  env = {{"OMP_NUM_THREADS", "128"}, {"OMP_WAIT_POLICY", "ACTIVE"}};
  assert(apply(env, 16, defaults));
  assert(env.at("OMP_NUM_THREADS") == "16" && env.at("OMP_WAIT_POLICY") == "ACTIVE");
  assert(defaults == "OMP_NUM_THREADS=16");
  env = {{"OMP_NUM_THREADS", "32,4,2"}};
  assert(apply(env, 8, defaults) && env.at("OMP_NUM_THREADS") == "8,4,2");
  assert(defaults.find("OMP_NUM_THREADS=8,4,2|") == 0);
  env = {{"OMP_NUM_THREADS", "4,2"}};
  assert(apply(env, 8, defaults) && env.at("OMP_NUM_THREADS") == "4,2");
  assert(defaults.find("OMP_NUM_THREADS=4,2|") == 0);
  env = {{"OMP_NUM_THREADS", "invalid"}, {"OMP_WAIT_POLICY", ""}};
  assert(apply(env, 8, defaults));
  assert(env.at("OMP_NUM_THREADS") == "invalid" && env.at("OMP_WAIT_POLICY").empty());
  assert(defaults.empty());
  for (const char *invalid : {"", "4,", "4,0", "4,x", "4|KMP_BLOCKTIME=9"}) {
    env = {{"OMP_NUM_THREADS", invalid}, {"OMP_WAIT_POLICY", "ACTIVE"}};
    assert(apply(env, 2, defaults) && env.at("OMP_NUM_THREADS") == invalid);
    assert(defaults.empty());
  }
  for (const char *key : {"KMP_LIBRARY", "KMP_BLOCKTIME"}) {
    env = {{key, ""}};
    assert(apply(env, 8, defaults));
    assert(env.at(key).empty() && env.count("OMP_WAIT_POLICY") == 0);
    assert(defaults == "OMP_NUM_THREADS=8");
  }
  env = {{"KMP_BLOCKTIME", "200"}, {"KMP_AFFINITY", "compact"}};
  assert(apply(env, 8, defaults));
  assert(env.at("KMP_BLOCKTIME") == "200" && env.at("KMP_AFFINITY") == "compact");
  assert(defaults == "OMP_NUM_THREADS=8");
  env = {{"OB_CUVS_HOST_THREADS_AUTO", "0"}};
  const auto unchanged = env;
  assert(apply(env, 8, defaults) && env == unchanged && defaults.empty());
  env = {{"OB_CUVS_HOST_THREADS_AUTO", "1"}};
  assert(apply(env, 24, defaults) && env.at("OMP_NUM_THREADS") == "24");
  env.clear();
  assert(!apply(env, 8, defaults, false) && env.empty());
  assert(apply(env, 0, defaults) && env.at("OMP_NUM_THREADS") == "1");
  std::cout << "host_cpu_runtime policy: PASS\n";
}
#else
int main()
{
  const auto budget = seekdb_cuvs::host_cpu_budget();
  const char *configured = std::getenv("OMP_NUM_THREADS");
  const char *wait = std::getenv("OMP_WAIT_POLICY");
  const char *automatic = std::getenv("OB_CUVS_HOST_THREADS_AUTO");
  const bool enabled = automatic == nullptr || std::strcmp(automatic, "0") != 0;
  const int main_max = omp_get_max_threads();
  const int main_blocktime = kmp_get_blocktime();
  std::cout << "constructor budget=" << budget.threads
            << " OMP_NUM_THREADS=" << (configured ? configured : "unset")
            << " OMP_WAIT_POLICY=" << (wait ? wait : "unset")
            << " main_max=" << main_max << " main_blocktime=" << main_blocktime;
#ifdef SEEKDB_CUVS_RUNTIME_PREINIT_PROBE
  std::cout << " preinit_max=" << preinit_threads;
#endif
  std::cout << '\n';
  int team_size = 0, child_max = 0, child_blocktime = -1;
  std::thread child([&] {
    child_max = omp_get_max_threads();
    child_blocktime = kmp_get_blocktime();
#pragma omp parallel
    {
#pragma omp single
      team_size = omp_get_num_threads();
    }
  });
  child.join();
  std::cout << "new std::thread actual OpenMP team=" << team_size
            << " max=" << child_max << " blocktime=" << child_blocktime << '\n';
  if (enabled && configured && seekdb_cuvs::valid_thread_list(configured)) {
    const int expected = seekdb_cuvs::cpu_budget_detail::positive_limit(configured, true);
    assert(main_max == expected && child_max == expected);
    if (!omp_get_dynamic()) assert(team_size == expected);
  }
  if (enabled && wait && std::strcmp(wait, "PASSIVE") == 0 &&
      std::getenv("KMP_LIBRARY") == nullptr && std::getenv("KMP_BLOCKTIME") == nullptr) {
    assert(main_blocktime == 0 && child_blocktime == 0);
  }
  std::cout << "host_cpu_runtime actual LLVM probe: PASS\n";
}
#endif
