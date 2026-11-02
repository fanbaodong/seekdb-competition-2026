/* Host CPU budget discovery for the GPU bridge. No GPU or OpenMP dependency. */
#ifndef SEEKDB_CUVS_HOST_CPU_BUDGET_H
#define SEEKDB_CUVS_HOST_CPU_BUDGET_H

#include <algorithm>
#include <cerrno>
#include <climits>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <sstream>
#include <string>
#include <vector>
#ifdef __linux__
#include <sched.h>
#endif

namespace seekdb_cuvs {

struct HostCpuBudget {
  int affinity_cpus = 1;
  int quota_cpus = 0;  // Zero means no readable finite quota, not zero CPUs.
  int user_limit = 0;
  int threads = 1;
};

using CpuBudgetReader = std::function<bool(const std::string &, std::string &)>;

namespace cpu_budget_detail {

inline int positive_limit(const std::string &value, bool allow_list = false)
{
  const char *begin = value.c_str();
  while (*begin == ' ' || *begin == '\t') ++begin;
  if (*begin < '0' || *begin > '9') return 0;
  errno = 0;
  char *end = nullptr;
  const unsigned long long parsed = std::strtoull(begin, &end, 10);
  if (errno == ERANGE || parsed == 0 || parsed > INT_MAX) return 0;
  while (*end == ' ' || *end == '\t' || *end == '\n' || *end == '\r') ++end;
  if (*end != '\0' && !(allow_list && *end == ',')) return 0;
  return static_cast<int>(parsed);
}

inline int quota_limit(const std::string &quota, const std::string &period)
{
  auto parse = [](const std::string &s, unsigned long long &value) {
    if (s.empty() || s[0] < '0' || s[0] > '9') return false;
    errno = 0;
    char *end = nullptr;
    value = std::strtoull(s.c_str(), &end, 10);
    return errno != ERANGE && end != s.c_str() && *end == '\0' && value > 0;
  };
  unsigned long long q = 0, p = 0;
  if (!parse(quota, q) || !parse(period, p)) return 0;
  // Floor fractional CPU quotas to avoid repeatedly exhausting the CPU period.
  // Sub-one-CPU quotas still require one host thread to make progress.
  return static_cast<int>(std::min<unsigned long long>(INT_MAX,
      std::max<unsigned long long>(1, q / p)));
}

inline bool has_controller(const std::string &list, const std::string &name)
{
  std::istringstream in(list);
  std::string item;
  while (std::getline(in, item, ',')) if (item == name) return true;
  return false;
}

inline std::string unescape_mount_path(const std::string &path)
{
  std::string result;
  for (size_t i = 0; i < path.size(); ++i) {
    if (path[i] == '\\' && i + 3 < path.size() &&
        path[i + 1] >= '0' && path[i + 1] <= '7' &&
        path[i + 2] >= '0' && path[i + 2] <= '7' &&
        path[i + 3] >= '0' && path[i + 3] <= '7') {
      result.push_back(static_cast<char>((path[i + 1] - '0') * 64 +
          (path[i + 2] - '0') * 8 + path[i + 3] - '0'));
      i += 3;
    } else result.push_back(path[i]);
  }
  return result;
}

inline bool valid_absolute_path(const std::string &path)
{
  if (path.empty() || path[0] != '/' || path.find('\0') != std::string::npos) return false;
  std::istringstream in(path);
  std::string part;
  while (std::getline(in, part, '/')) if (part == ".." || part == ".") return false;
  return true;
}

inline std::string append_path(const std::string &left, const std::string &right)
{
  if (right.empty() || right == "/") return left;
  return (left == "/" ? "" : left) + right;
}

inline void tighten(int value, int &limit)
{
  if (value > 0 && (limit == 0 || value < limit)) limit = value;
}

inline void read_quota_ancestors(const CpuBudgetReader &read,
                                std::string leaf, const std::string &mount,
                                bool unified, int &limit)
{
  for (;;) {
    std::string text, quota, period;
    if (unified) {
      if (read(append_path(leaf, "/cpu.max"), text)) {
        std::istringstream in(text);
        if (in >> quota >> period) tighten(quota_limit(quota, period), limit);
      }
    } else {
      std::string period_text;
      if (read(append_path(leaf, "/cpu.cfs_quota_us"), text) &&
          read(append_path(leaf, "/cpu.cfs_period_us"), period_text)) {
        std::istringstream qin(text), pin(period_text);
        if ((qin >> quota) && (pin >> period)) tighten(quota_limit(quota, period), limit);
      }
    }
    if (leaf == mount) break;
    const size_t slash = leaf.rfind('/');
    if (slash == std::string::npos || slash < mount.size()) leaf = mount;
    else leaf.resize(slash);
  }
}

inline void cgroup_limits(const CpuBudgetReader &read, int &limit)
{
  std::string groups, mounts;
  const bool have_groups = read("/proc/self/cgroup", groups);
  const bool have_mounts = read("/proc/self/mountinfo", mounts);
  std::string unified_group, cpu_group;
  if (have_groups) {
    std::istringstream lines(groups);
    std::string line;
    while (std::getline(lines, line)) {
      const size_t first = line.find(':'), second = line.find(':', first + 1);
      if (first == std::string::npos || second == std::string::npos) continue;
      const std::string controllers = line.substr(first + 1, second - first - 1);
      const std::string path = line.substr(second + 1);
      if (!valid_absolute_path(path)) continue;
      if (controllers.empty()) unified_group = path;
      else if (has_controller(controllers, "cpu")) cpu_group = path;
    }
  }
  if (have_mounts) {
    std::istringstream lines(mounts);
    std::string line;
    while (std::getline(lines, line)) {
      const size_t separator = line.find(" - ");
      if (separator == std::string::npos) continue;
      std::istringstream left(line.substr(0, separator)), right(line.substr(separator + 3));
      std::string id, parent, device, root, mount, options, type, source, super_options;
      if (!(left >> id >> parent >> device >> root >> mount >> options) ||
          !(right >> type >> source >> super_options)) continue;
      const bool unified = type == "cgroup2";
      if (!unified && !(type == "cgroup" && has_controller(super_options, "cpu"))) continue;
      root = unescape_mount_path(root);
      mount = unescape_mount_path(mount);
      if (!valid_absolute_path(root) || !valid_absolute_path(mount)) continue;
      const std::string &group = unified ? unified_group : cpu_group;
      if (group.empty()) continue;
      std::string suffix;
      if (root == "/") suffix = group;
      else if (group == root) suffix = "/";
      else if (group.compare(0, root.size() + 1, root + "/") == 0) suffix = group.substr(root.size());
      else continue;  // A mount of another cgroup does not describe this process.
      read_quota_ancestors(read, append_path(mount, suffix), mount, unified, limit);
    }
  }
  if (!have_groups || !have_mounts) {
    // Common namespace roots, used only when proc metadata is unavailable.
    read_quota_ancestors(read, "/sys/fs/cgroup", "/sys/fs/cgroup", true, limit);
    read_quota_ancestors(read, "/sys/fs/cgroup/cpu", "/sys/fs/cgroup/cpu", false, limit);
    read_quota_ancestors(read, "/sys/fs/cgroup/cpu,cpuacct", "/sys/fs/cgroup/cpu,cpuacct", false, limit);
  }
}

}  // namespace cpu_budget_detail

// The reader overload makes namespaces, hierarchy limits and missing files
// testable without changing the process's real resource configuration.
inline HostCpuBudget host_cpu_budget(const CpuBudgetReader &read, int affinity_cpus,
                                    const char *omp_num_threads, const char *omp_thread_limit)
{
  HostCpuBudget result;
  result.affinity_cpus = std::max(1, affinity_cpus);
  cpu_budget_detail::cgroup_limits(read, result.quota_cpus);
  if (omp_num_threads) cpu_budget_detail::tighten(
      cpu_budget_detail::positive_limit(omp_num_threads, true), result.user_limit);
  if (omp_thread_limit) cpu_budget_detail::tighten(
      cpu_budget_detail::positive_limit(omp_thread_limit), result.user_limit);
  result.threads = result.affinity_cpus;
  if (result.quota_cpus > 0) result.threads = std::min(result.threads, result.quota_cpus);
  if (result.user_limit > 0) result.threads = std::min(result.threads, result.user_limit);
  return result;
}

inline HostCpuBudget host_cpu_budget()
{
  int affinity_cpus = 1;  // Conservative fallback if affinity is unavailable.
#ifdef __linux__
  cpu_set_t mask;
  CPU_ZERO(&mask);
  if (::sched_getaffinity(0, sizeof(mask), &mask) == 0) affinity_cpus = CPU_COUNT(&mask);
#endif
  const CpuBudgetReader read = [](const std::string &path, std::string &text) {
    std::ifstream input(path);
    if (!input) return false;
    std::ostringstream contents;
    contents << input.rdbuf();
    if (input.bad()) return false;
    text = contents.str();
    return true;
  };
  return host_cpu_budget(read, affinity_cpus, std::getenv("OMP_NUM_THREADS"),
                         std::getenv("OMP_THREAD_LIMIT"));
}

}  // namespace seekdb_cuvs
#endif
