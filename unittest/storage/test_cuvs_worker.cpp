// Standalone: g++ -std=c++17 -pthread -Isrc/oblib this_file.cpp
// -Wl,--wrap=pthread_create,--wrap=pthread_attr_init,--wrap=pthread_attr_setstacksize
#include "lib/vector/cuvs_worker.h"
#include <atomic>
#include <cassert>
#include <cerrno>
#include <cstdio>
#include <stdexcept>
#include <thread>
#include <vector>

static int fault = 0;
extern "C" int __real_pthread_create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
extern "C" int __real_pthread_attr_init(pthread_attr_t *);
extern "C" int __real_pthread_attr_setstacksize(pthread_attr_t *, size_t);
extern "C" int __wrap_pthread_create(pthread_t *t, const pthread_attr_t *a, void *(*f)(void *), void *p)
{ return fault == 3 ? EAGAIN : __real_pthread_create(t, a, f, p); }
extern "C" int __wrap_pthread_attr_init(pthread_attr_t *a)
{ return fault == 1 ? ENOMEM : __real_pthread_attr_init(a); }
extern "C" int __wrap_pthread_attr_setstacksize(pthread_attr_t *a, size_t s)
{ return fault == 2 ? EINVAL : __real_pthread_attr_setstacksize(a, s); }

int main()
{
  using oceanbase::common::CuvsWorker;
  for (int mode = 1; mode <= 3; ++mode) {
    CuvsWorker worker;
    int calls = 0;
    fault = mode;
    assert(!worker.run([&] { ++calls; }));
    assert(calls == 0);
    fault = 0;
    assert(worker.run([&] { ++calls; }));
    assert(calls == 1);
  }
  {
    CuvsWorker worker;
    pthread_t id{};
    assert(worker.run([&] { id = pthread_self(); }));
    assert(!worker.run([] { throw std::runtime_error("injected failure"); }));
    std::atomic<int> calls{0}, active{0};
    std::vector<std::thread> producers;
    for (int t = 0; t < 8; ++t) {
      producers.emplace_back([&] {
        for (int i = 0; i < 1000; ++i) {
          int result = -1;
          assert(worker.run([&] {
            assert(active.fetch_add(1) == 0);
            assert(pthread_equal(id, pthread_self()));
            result = i;
            ++calls;
            assert(active.fetch_sub(1) == 1);
          }));
          assert(result == i);
        }
      });
    }
    for (auto &t : producers) { t.join(); }
    assert(calls == 8000);
  } // idle worker must stop and join rather than hang on condvar destruction.
  std::puts("PASS: 3 startup faults/retries, exception recovery, 8000 concurrent jobs, shutdown");
}
