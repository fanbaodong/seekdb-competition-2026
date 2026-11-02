#include "host_cpu_budget.h"
#include <cassert>
#include <iostream>
#include <map>

using Files = std::map<std::string, std::string>;
using seekdb_cuvs::HostCpuBudget;

static HostCpuBudget budget(const Files &files, int affinity = 64,
                           const char *threads = nullptr, const char *limit = nullptr)
{
  return seekdb_cuvs::host_cpu_budget([&](const std::string &path, std::string &text) {
    auto it = files.find(path);
    if (it == files.end()) return false;
    text = it->second;
    return true;
  }, affinity, threads, limit);
}

static Files v2()
{
  return {{"/proc/self/cgroup", "0::/parent/worker\n"},
          {"/proc/self/mountinfo", "42 21 0:9 / /sys/fs/cgroup rw - cgroup2 cgroup rw\n"}};
}

int main()
{
  assert(budget({}).threads == 64);
  assert(budget({}, 0).threads == 1);
  auto fs = v2();
  fs["/sys/fs/cgroup/cpu.max"] = "max 100000\n";
  fs["/sys/fs/cgroup/parent/cpu.max"] = "2400000 100000\n";
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "1600000 100000\n";
  assert(budget(fs).threads == 16);
  assert(budget(fs, 8).threads == 8);
  assert(budget(fs, 64, "4").threads == 4);
  assert(budget(fs, 64, "32", "3").threads == 3);
  assert(budget(fs, 64, " 2,4 ").threads == 2);
  assert(budget(fs, 64, "invalid", "-1").threads == 16);
  assert(budget(fs, 64, "999999999999999999999999").threads == 16);
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "max 100000";
  assert(budget(fs).threads == 24);  // Parent limit must still apply.
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "250000 100000";
  assert(budget(fs).threads == 2);  // Fractional quota rounds down.
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "50000 100000";
  assert(budget(fs).threads == 1);
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "100000 0";
  assert(budget(fs).threads == 24);
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "0 100000";
  assert(budget(fs).threads == 24);
  fs["/sys/fs/cgroup/parent/worker/cpu.max"] = "18446744073709551615 1";
  assert(budget(fs).threads == 24);  // No overflow before parent comparison.
  fs.erase("/sys/fs/cgroup/parent/cpu.max");
  assert(budget(fs).threads == 64);

  fs = {{"/proc/self/cgroup", "7:cpu,cpuacct:/slice/job\n1:memory:/ignored\n"},
        {"/proc/self/mountinfo", "1 2 0:3 / /cg/cpu rw - cgroup cgroup rw,cpu,cpuacct\n"},
        {"/cg/cpu/cpu.cfs_quota_us", "-1"}, {"/cg/cpu/cpu.cfs_period_us", "100000"},
        {"/cg/cpu/slice/cpu.cfs_quota_us", "600000"}, {"/cg/cpu/slice/cpu.cfs_period_us", "100000"},
        {"/cg/cpu/slice/job/cpu.cfs_quota_us", "-1"}, {"/cg/cpu/slice/job/cpu.cfs_period_us", "100000"}};
  assert(budget(fs).threads == 6);
  fs["/cg/cpu/slice/job/cpu.cfs_quota_us"] = "350000";
  assert(budget(fs).threads == 3);
  fs.erase("/cg/cpu/slice/job/cpu.cfs_period_us");
  assert(budget(fs).threads == 6);

  fs = {{"/proc/self/cgroup", "0::/parent/worker\n"},
        {"/proc/self/mountinfo", "1 2 0:3 /parent /cg/container rw - cgroup2 cgroup rw\n"},
        {"/cg/container/cpu.max", "400000 100000"},
        {"/cg/container/worker/cpu.max", "max 100000"},
        {"/cg/cpu.max", "100000 100000"}};
  assert(budget(fs).threads == 4);  // Do not inspect outside this cgroup mount.
  fs["/proc/self/cgroup"] = "0::/\n";
  // A mount rooted at /parent is not the process's / cgroup. Both proc files
  // are readable, so do not guess a fallback or apply another group's quota.
  assert(budget(fs).threads == 64);
  // In a matching private cgroup namespace, mountinfo also exposes root=/.
  fs["/proc/self/mountinfo"] = "1 2 0:3 / /cg/container rw - cgroup2 cgroup rw\n";
  assert(budget(fs).threads == 4);
  fs["/proc/self/cgroup"] = "0::/parent/../other\n";
  assert(budget(fs).threads == 64);  // Reject malformed paths.
  fs = {{"/proc/self/cgroup", "0::/\n"},
        {"/proc/self/mountinfo", "1 2 0:3 / /cg/space\\040name rw - cgroup2 cgroup rw\n"},
        {"/cg/space name/cpu.max", "700000 100000"}};
  assert(budget(fs).threads == 7);
  fs = {{"/proc/self/cgroup", "0::/\n"},
        {"/proc/self/mountinfo", "1 2 0:3 / /sys/fs/cgroup rw - cgroup2 cgroup rw\n"
                                 "3 2 0:3 /other-group /other-cg rw - cgroup2 cgroup rw\n"},
        {"/sys/fs/cgroup/cpu.max", "1600000 100000"},
        {"/other-cg/cpu.max", "100000 100000"}};
  assert(budget(fs, 128).threads == 16);  // Ignore unrelated subtree bind mount.
  assert(budget({{"/sys/fs/cgroup/cpu.max", "900000 100000"}}).threads == 9);
  assert(budget({{"/sys/fs/cgroup/cpu/cpu.cfs_quota_us", "200000"},
                 {"/sys/fs/cgroup/cpu/cpu.cfs_period_us", "100000"}}).threads == 2);

  const auto live = seekdb_cuvs::host_cpu_budget();
  assert(live.threads >= 1 && live.threads <= live.affinity_cpus);
  std::cout << "host_cpu_budget: PASS; live affinity=" << live.affinity_cpus
            << " quota=" << live.quota_cpus << " threads=" << live.threads << '\n';
}
