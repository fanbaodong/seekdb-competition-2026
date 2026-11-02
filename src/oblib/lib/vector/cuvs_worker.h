#pragma once

#include <pthread.h>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <utility>

namespace oceanbase { namespace common {

// Synchronous dispatch onto a reusable, large-stack GPU worker. Each caller
// owns its captured job arguments until run() returns. No GPU library needed.
class CuvsWorker {
public:
  CuvsWorker() = default;
  CuvsWorker(const CuvsWorker &) = delete;
  CuvsWorker &operator=(const CuvsWorker &) = delete;
  ~CuvsWorker()
  {
    std::lock_guard<std::mutex> submit(submit_mu_);
    if (started_) {
      {
        std::lock_guard<std::mutex> lock(mu_);
        stopping_ = true;
      }
      ready_.notify_one();
      pthread_join(thread_, nullptr);
    }
  }

  bool run(std::function<void()> job)
  {
    // Serialize producers through completion, independently of index locks.
    std::lock_guard<std::mutex> submit(submit_mu_);
    if (!started_) {
      pthread_attr_t attr;
      if (pthread_attr_init(&attr) != 0) { return false; }
      int rc = pthread_attr_setstacksize(&attr, 32UL * 1024 * 1024);
      if (rc == 0) { rc = pthread_create(&thread_, &attr, entry, this); }
      pthread_attr_destroy(&attr);
      if (rc != 0) { return false; }
      started_ = true;
    }
    std::unique_lock<std::mutex> lock(mu_);
    job_ = std::move(job);
    ok_ = false;
    pending_ = true;
    ready_.notify_one();
    done_.wait(lock, [this] { return !pending_; });
    return ok_;
  }

private:
  static void *entry(void *arg)
  {
    static_cast<CuvsWorker *>(arg)->loop();
    return nullptr;
  }
  void loop()
  {
    std::unique_lock<std::mutex> lock(mu_);
    for (;;) {
      ready_.wait(lock, [this] { return pending_ || stopping_; });
      if (stopping_) { return; }
      auto job = std::move(job_);
      lock.unlock();
      bool ok = false;
      try { job(); ok = true; } catch (...) { /* Report failure to caller. */ }
      job = nullptr;
      lock.lock();
      ok_ = ok;
      pending_ = false;
      done_.notify_one();
    }
  }
  std::mutex submit_mu_, mu_;
  std::condition_variable ready_, done_;
  std::function<void()> job_;
  pthread_t thread_{};
  bool started_ = false, pending_ = false, stopping_ = false, ok_ = false;
};

}} // namespace oceanbase::common
