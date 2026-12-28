#include "yukinal/desktop_host/sidecar.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <iomanip>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string_view>
#include <thread>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#else
#include <cerrno>
#include <fcntl.h>
#include <signal.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
extern char** environ;
#endif

namespace yukinal::desktop_host {
namespace {

constexpr std::size_t kMaxFrameBytes = 24 * 1024 * 1024;
constexpr std::size_t kLogCapacity = 200;
constexpr std::size_t kLogLineBytes = 4'000;
// Host RPCs run on a small pool rather than one thread so a blocking
// `host.tool.execute` (an MCP call) does not also block the `host.tool.cancel`
// that is meant to interrupt it.
constexpr std::size_t kHostWorkerCount = 4;

std::string iso8601_now() {
  const auto now = std::chrono::system_clock::now();
  const auto time = std::chrono::system_clock::to_time_t(now);
  std::tm utc{};
#ifdef _WIN32
  gmtime_s(&utc, &time);
#else
  gmtime_r(&time, &utc);
#endif
  std::ostringstream rendered;
  rendered << std::put_time(&utc, "%Y-%m-%dT%H:%M:%SZ");
  return rendered.str();
}

std::string truncate_log_line(const std::string& value) {
  if (value.size() <= kLogLineBytes) return value;
  return value.substr(0, kLogLineBytes) + "...[truncated]";
}

}  // namespace

struct SidecarClient::Impl {
  struct PendingRequest {
    std::mutex mutex;
    std::condition_variable cv;
    bool done = false;
    bool has_error = false;
    int error_code = 0;
    std::string error_message;
    nlohmann::json result;
  };

  struct HostRequest {
    long long id = 0;
    std::string method;
    nlohmann::json params;
  };

  mutable std::mutex mutex;
  std::condition_variable exited_cv;
  std::mutex lifecycle_mutex;
  std::mutex supervisor_mutex;
  std::condition_variable supervisor_cv;
  std::mutex io_mutex;
  std::mutex log_mutex;

  SidecarLaunch launch;
  SidecarRestartPolicy restart_policy;
  HostHandler host_handler;
  NotificationSink notification_sink;

  bool running = false;
  bool exited = true;
  bool host_shutdown = false;
  bool process_started = false;
  bool ready_once = false;
  bool manual_stop = false;
  bool supervisor_shutdown = false;
  bool restart_requested = false;
  std::uint32_t restart_attempts = 0;
  std::chrono::steady_clock::time_point last_started_steady{};
  std::uint32_t pid = 0;
  std::string entry;
  std::string protocol_version;
  std::string agent_version;
  std::size_t tool_count = 0;
  std::string started_at;
  std::optional<SidecarExitInfo> last_exit;
  std::optional<SidecarRestartInfo> restart;

  long long next_request_id = 1;
  std::map<long long, std::shared_ptr<PendingRequest>> pending;

  std::mutex host_mutex;
  std::condition_variable host_cv;
  std::deque<HostRequest> host_queue;
  // Cancellation tokens for in-flight host requests, keyed by JSON-RPC id.
  std::mutex cancel_mutex;
  std::map<long long, std::shared_ptr<std::atomic<bool>>> cancellations;

  std::deque<std::string> logs;
  std::string stderr_partial;

#ifdef _WIN32
  HANDLE process = nullptr;
  HANDLE stdin_write = nullptr;
  HANDLE stdout_read = nullptr;
  HANDLE stderr_read = nullptr;
#else
  int stdin_write = -1;
  int stdout_read = -1;
  int stderr_read = -1;
  pid_t child_pid = -1;
#endif

  std::thread supervisor_thread;
  std::thread monitor_thread;
  std::thread stdout_thread;
  std::thread stderr_thread;
  std::vector<std::thread> host_workers;

  void shutdown_all() {
    {
      std::lock_guard lock(supervisor_mutex);
      supervisor_shutdown = true;
      manual_stop = true;
      restart_requested = false;
    }
    supervisor_cv.notify_all();
    if (supervisor_thread.joinable()) supervisor_thread.join();
    if (process_started || monitor_thread.joinable() || stdout_thread.joinable() ||
        stderr_thread.joinable() || !host_workers.empty()) {
      reset();
    }
  }

  ~Impl() { shutdown_all(); }

  // --- framing and I/O -----------------------------------------------------

  void append_log(const std::string& line) {
    std::lock_guard lock(log_mutex);
    logs.push_back(truncate_log_line(line));
    while (logs.size() > kLogCapacity) logs.pop_front();
  }

  void append_stderr_chunk(const std::string& chunk) {
    std::lock_guard lock(log_mutex);
    stderr_partial += chunk;
    std::size_t start = 0;
    for (;;) {
      const auto newline = stderr_partial.find('\n', start);
      if (newline == std::string::npos) break;
      auto line = stderr_partial.substr(start, newline - start);
      if (!line.empty() && line.back() == '\r') line.pop_back();
      if (!line.empty()) logs.push_back(truncate_log_line(line));
      start = newline + 1;
    }
    if (start > 0) stderr_partial.erase(0, start);
    while (logs.size() > kLogCapacity) logs.pop_front();
    if (stderr_partial.size() > kMaxFrameBytes) {
      logs.push_back(truncate_log_line(stderr_partial));
      stderr_partial.clear();
    }
  }

  void process_stdout_buffer(std::string& buffer) {
    std::size_t start = 0;
    for (;;) {
      const auto newline = buffer.find('\n', start);
      if (newline == std::string::npos) break;
      auto line = buffer.substr(start, newline - start);
      if (!line.empty() && line.back() == '\r') line.pop_back();
      process_frame_line(line);
      start = newline + 1;
    }
    if (start > 0) buffer.erase(0, start);
    if (buffer.size() > kMaxFrameBytes) {
      append_log("dropped oversized sidecar frame");
      buffer.clear();
    }
  }

  void process_frame_line(const std::string& line) {
    if (line.empty()) return;
    nlohmann::json frame;
    try {
      frame = nlohmann::json::parse(line);
    } catch (const nlohmann::json::exception&) {
      append_log("dropped malformed sidecar frame");
      return;
    }
    if (!frame.is_object()) return;

    if (frame.contains("method") && frame.at("method").is_string()) {
      const auto method = frame.at("method").get<std::string>();
      const auto params = frame.contains("params") ? frame.at("params") : nlohmann::json::object();
      if (frame.contains("id") && frame.at("id").is_number_integer()) {
        enqueue_host_request(frame.at("id").get<long long>(), method, params);
      } else {
        deliver_notification(method, params);
      }
      return;
    }
    if (frame.contains("id") && frame.at("id").is_number_integer() &&
        (frame.contains("result") || frame.contains("error"))) {
      complete_request(frame.at("id").get<long long>(), frame);
    }
  }

  void complete_request(long long id, const nlohmann::json& frame) {
    std::shared_ptr<PendingRequest> pending_request;
    {
      std::lock_guard lock(mutex);
      const auto found = pending.find(id);
      if (found == pending.end()) return;
      pending_request = found->second;
      pending.erase(found);
    }
    std::lock_guard lock(pending_request->mutex);
    if (frame.contains("error")) {
      const auto& error = frame.at("error");
      pending_request->has_error = true;
      pending_request->error_code =
          error.is_object() && error.contains("code") && error.at("code").is_number_integer()
              ? error.at("code").get<int>()
              : -32603;
      pending_request->error_message =
          error.is_object() && error.contains("message") && error.at("message").is_string()
              ? error.at("message").get<std::string>()
              : "The Agent sidecar request failed";
    } else {
      pending_request->result = frame.at("result");
    }
    pending_request->done = true;
    pending_request->cv.notify_all();
  }

  void enqueue_host_request(long long id, std::string method, nlohmann::json params) {
    {
      std::lock_guard lock(host_mutex);
      if (host_shutdown) return;
      host_queue.push_back(HostRequest{id, std::move(method), std::move(params)});
    }
    host_cv.notify_one();
  }

  void deliver_notification(const std::string& method, const nlohmann::json& params) {
    NotificationSink sink;
    {
      std::lock_guard lock(mutex);
      sink = notification_sink;
    }
    if (!sink) return;
    try {
      sink(method, params);
    } catch (...) {
      // A UI notification failure must not tear down the sidecar transport.
    }
  }

  bool write_line(const nlohmann::json& frame, std::string& error) {
    const auto serialized = frame.dump();
    if (serialized.size() > kMaxFrameBytes) {
      error = "The Agent sidecar frame exceeded its size limit";
      return false;
    }
    std::string payload = serialized;
    payload.push_back('\n');
    std::lock_guard lock(io_mutex);
#ifdef _WIN32
    if (stdin_write == nullptr) {
      error = "The Agent sidecar is not running";
      return false;
    }
    DWORD written = 0;
    std::size_t offset = 0;
    while (offset < payload.size()) {
      const auto remaining =
          static_cast<DWORD>(std::min<std::size_t>(payload.size() - offset, 1 << 20));
      if (!WriteFile(stdin_write, payload.data() + offset, remaining, &written, nullptr) ||
          written == 0) {
        error = "Could not write to the Agent sidecar";
        return false;
      }
      offset += written;
    }
    return true;
#else
    if (stdin_write < 0) {
      error = "The Agent sidecar is not running";
      return false;
    }
    std::size_t offset = 0;
    while (offset < payload.size()) {
      const auto written =
          ::write(stdin_write, payload.data() + offset, payload.size() - offset);
      if (written < 0) {
        if (errno == EINTR) continue;
        error = "Could not write to the Agent sidecar";
        return false;
      }
      offset += static_cast<std::size_t>(written);
    }
    return true;
#endif
  }

  // --- process management --------------------------------------------------

  void close_stdin() {
    std::lock_guard lock(io_mutex);
#ifdef _WIN32
    if (stdin_write != nullptr) {
      CloseHandle(stdin_write);
      stdin_write = nullptr;
    }
#else
    if (stdin_write >= 0) {
      close(stdin_write);
      stdin_write = -1;
    }
#endif
  }

  void cleanup_handles() {
    std::lock_guard lock(io_mutex);
#ifdef _WIN32
    if (stdout_read != nullptr) {
      CloseHandle(stdout_read);
      stdout_read = nullptr;
    }
    if (stderr_read != nullptr) {
      CloseHandle(stderr_read);
      stderr_read = nullptr;
    }
    if (process != nullptr) {
      CloseHandle(process);
      process = nullptr;
    }
#else
    if (stdout_read >= 0) {
      close(stdout_read);
      stdout_read = -1;
    }
    if (stderr_read >= 0) {
      close(stderr_read);
      stderr_read = -1;
    }
    child_pid = -1;
#endif
    process_started = false;
  }

  void terminate_process() {
#ifdef _WIN32
    HANDLE handle = nullptr;
    {
      std::lock_guard lock(io_mutex);
      handle = process;
    }
    if (handle != nullptr) TerminateProcess(handle, 1);
#else
    pid_t pid = -1;
    {
      std::lock_guard lock(io_mutex);
      pid = child_pid;
    }
    if (pid > 0) {
      kill(pid, SIGTERM);
      if (monitor_thread.joinable()) {
        std::unique_lock lock(mutex);
        if (exited_cv.wait_for(lock, std::chrono::milliseconds(1000),
                               [this] { return exited; })) {
          return;
        }
      } else {
        for (int attempt = 0; attempt < 20; ++attempt) {
          int status = 0;
          if (waitpid(pid, &status, WNOHANG) == pid) return;
          std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
      }
      kill(pid, SIGKILL);
    }
#endif
  }

  void notify_pending_of_exit() {
    std::map<long long, std::shared_ptr<PendingRequest>> outstanding;
    {
      std::lock_guard lock(mutex);
      outstanding.swap(pending);
    }
    for (auto& item : outstanding) {
      std::lock_guard lock(item.second->mutex);
      item.second->has_error = true;
      item.second->error_code = -32603;
      item.second->error_message = "The Agent sidecar exited before answering";
      item.second->done = true;
      item.second->cv.notify_all();
    }
  }

  void monitor_process() {
    std::optional<SidecarExitInfo> exit_info;
#ifdef _WIN32
    const auto waited =
        process == nullptr ? WAIT_OBJECT_0 : WaitForSingleObject(process, INFINITE);
    if (waited == WAIT_OBJECT_0 && process != nullptr) {
      DWORD code = 0;
      if (GetExitCodeProcess(process, &code)) {
        exit_info = SidecarExitInfo{static_cast<int>(code), std::string(), iso8601_now()};
      }
    }
#else
    if (child_pid > 0) {
      int status = 0;
      if (waitpid(child_pid, &status, 0) == child_pid) {
        if (WIFEXITED(status)) {
          exit_info = SidecarExitInfo{WEXITSTATUS(status), std::string(), iso8601_now()};
        } else if (WIFSIGNALED(status)) {
          exit_info =
              SidecarExitInfo{std::nullopt, std::to_string(WTERMSIG(status)), iso8601_now()};
        }
      }
    }
#endif
    bool should_supervise = false;
    {
      std::lock_guard lock(mutex);
      running = false;
      if (exit_info.has_value()) last_exit = exit_info;
      exited = true;
      should_supervise = ready_once;
    }
    exited_cv.notify_all();
    notify_pending_of_exit();
    if (should_supervise) {
      std::lock_guard lock(supervisor_mutex);
      if (!supervisor_shutdown && !manual_stop && restart_policy.enabled &&
          restart_policy.max_attempts > 0) {
        restart_requested = true;
        supervisor_cv.notify_one();
      }
    }
  }

  // Handles one `host.tool.cancel`: cancel the matching in-flight request and
  // answer with whether one was found. Best-effort, exactly like the retired Rust
  // host: the request may have completed between the Agent's abort and this frame.
  nlohmann::json cancel_host_request(const nlohmann::json& params) {
    long long request_id = 0;
    if (params.is_object() && params.contains("requestId") &&
        params.at("requestId").is_number_integer()) {
      request_id = params.at("requestId").get<long long>();
    }
    if (request_id <= 0) {
      throw SidecarRpcError(-32602, "host.tool.cancel requires a positive requestId");
    }
    std::shared_ptr<std::atomic<bool>> token;
    {
      std::lock_guard lock(cancel_mutex);
      const auto found = cancellations.find(request_id);
      if (found != cancellations.end()) {
        token = found->second;
        cancellations.erase(found);
      }
    }
    if (token != nullptr) token->store(true);
    return {{"cancelled", token != nullptr}};
  }

  void handle_host_frame(const HostRequest& request) {
    nlohmann::json response = {{"jsonrpc", "2.0"}, {"id", request.id}};
    try {
      if (request.method == "host.tool.cancel") {
        response["result"] = cancel_host_request(request.params);
      } else {
        auto cancel = std::make_shared<std::atomic<bool>>(false);
        {
          std::lock_guard lock(cancel_mutex);
          cancellations[request.id] = cancel;
        }
        auto forget = [this, id = request.id]() mutable {
          std::lock_guard lock(cancel_mutex);
          cancellations.erase(id);
        };
        HostHandler handler;
        {
          std::lock_guard lock(mutex);
          handler = host_handler;
        }
        if (!handler) {
          forget();
          throw SidecarRpcError(-32601, "The desktop host does not implement " + request.method);
        }
        try {
          response["result"] = handler(request.method, request.params, cancel);
        } catch (...) {
          forget();
          throw;
        }
        forget();
      }
    } catch (const SidecarRpcError& error) {
      response["error"] = {{"code", error.code()}, {"message", error.what()}};
    } catch (const std::exception& error) {
      response["error"] = {{"code", -32603}, {"message", error.what()}};
    }
    std::string ignored;
    (void)write_line(response, ignored);
  }

  void host_worker() {
    for (;;) {
      HostRequest request;
      {
        std::unique_lock lock(host_mutex);
        host_cv.wait(lock, [this] { return host_shutdown || !host_queue.empty(); });
        if (host_shutdown && host_queue.empty()) return;
        request = std::move(host_queue.front());
        host_queue.pop_front();
      }
      handle_host_frame(request);
    }
  }

  // Called when start() fails before any worker thread exists (for example a
  // spawn that never created a child). It publishes a stopped state without
  // waiting on a monitor thread that does not exist, so a following stop() or
  // status() cannot observe a half-started sidecar.
  void abort_start() {
    close_stdin();
    terminate_process();
    {
      std::lock_guard lock(mutex);
      running = false;
      exited = true;
      process_started = false;
      pid = 0;
    }
    exited_cv.notify_all();
    {
      std::lock_guard lock(host_mutex);
      host_shutdown = true;
    }
    host_cv.notify_all();
    cleanup_handles();
  }

  // Stop()'s last-resort state reset. It is used only after the child was
  // terminated and the monitor still did not publish an exit; clearing the
  // published lifecycle flags keeps stop()/status() from hanging forever.
  void force_exited_state() {
    {
      std::lock_guard lock(mutex);
      running = false;
      exited = true;
      pid = 0;
    }
    exited_cv.notify_all();
  }

  void reset() {
    close_stdin();
    // Give the Agent a short window to exit cleanly after stdin closes before
    // terminating it; a hard kill can leave its checkpoint SQLite in a bad state.
    bool exited_now = false;
    {
      std::unique_lock lock(mutex);
      exited_now = exited_cv.wait_for(lock, std::chrono::milliseconds(500),
                                      [this] { return exited; });
    }
    if (!exited_now) terminate_process();
    {
      std::lock_guard lock(host_mutex);
      host_shutdown = true;
    }
    host_cv.notify_all();
    if (monitor_thread.joinable()) monitor_thread.join();
    for (auto& worker : host_workers) {
      if (worker.joinable()) worker.join();
    }
    host_workers.clear();
    if (stdout_thread.joinable()) stdout_thread.join();
    if (stderr_thread.joinable()) stderr_thread.join();
    cleanup_handles();
    std::lock_guard lock(mutex);
    running = false;
    pid = 0;
  }
};

SidecarClient::SidecarClient() : impl_(std::make_unique<Impl>()) {
  impl_->supervisor_thread = std::thread([this] { supervisor_loop(); });
}
SidecarClient::~SidecarClient() {
  // Join every thread that dereferences `this->impl_` BEFORE `impl_` is reset:
  // libc++'s `std::unique_ptr::reset()` nulls the stored pointer before calling
  // `delete`, so joining those threads inside `~Impl()` segfaults on macOS.
  if (impl_) impl_->shutdown_all();
}

void SidecarClient::configure(SidecarLaunch launch) {
  std::lock_guard lock(impl_->mutex);
  impl_->launch = std::move(launch);
}

void SidecarClient::set_restart_policy(SidecarRestartPolicy policy) {
  std::lock_guard lock(impl_->supervisor_mutex);
  impl_->restart_policy = std::move(policy);
}

void SidecarClient::set_host_handler(HostHandler handler) {
  std::lock_guard lock(impl_->mutex);
  impl_->host_handler = std::move(handler);
}

void SidecarClient::set_notification_sink(NotificationSink sink) {
  std::lock_guard lock(impl_->mutex);
  impl_->notification_sink = std::move(sink);
}

SidecarStatus SidecarClient::status() const {
  std::lock_guard lock(impl_->mutex);
  SidecarStatus result;
  result.running = impl_->running;
  if (impl_->pid != 0) result.pid = impl_->pid;
  if (!impl_->protocol_version.empty()) result.protocol_version = impl_->protocol_version;
  if (!impl_->agent_version.empty()) result.agent_version = impl_->agent_version;
  if (!impl_->entry.empty()) result.entry = impl_->entry;
  if (!impl_->started_at.empty()) result.started_at = impl_->started_at;
  result.tool_count = impl_->tool_count;
  result.last_exit = impl_->last_exit;
  result.restart = impl_->restart;
  return result;
}

std::vector<std::string> SidecarClient::log_lines() const {
  std::lock_guard lock(impl_->log_mutex);
  return {impl_->logs.begin(), impl_->logs.end()};
}

std::size_t SidecarClient::log_capacity() const { return kLogCapacity; }

void SidecarClient::supervisor_loop() {
  for (;;) {
    SidecarRestartPolicy policy;
    {
      std::unique_lock lock(impl_->supervisor_mutex);
      impl_->supervisor_cv.wait(lock, [this] {
        return impl_->supervisor_shutdown || (!impl_->manual_stop && impl_->restart_requested);
      });
      if (impl_->supervisor_shutdown) return;
      impl_->restart_requested = false;
      policy = impl_->restart_policy;
    }

    if (!policy.enabled || policy.max_attempts == 0) continue;

    {
      std::lock_guard lock(impl_->mutex);
      if (impl_->last_started_steady != std::chrono::steady_clock::time_point{} &&
          std::chrono::steady_clock::now() - impl_->last_started_steady >=
              policy.stability_window) {
        impl_->restart_attempts = 0;
      }
    }

    for (;;) {
      std::uint32_t attempt = 0;
      {
        std::lock_guard lock(impl_->mutex);
        if (impl_->running) break;
        if (impl_->restart_attempts >= policy.max_attempts) {
          impl_->restart = SidecarRestartInfo{impl_->restart_attempts, policy.max_attempts, true,
                                              iso8601_now()};
          break;
        }
        attempt = impl_->restart_attempts + 1;
      }

      auto delay = policy.initial_backoff;
      for (std::uint32_t step = 1; step < attempt && delay < policy.max_backoff; ++step) {
        delay = std::min(policy.max_backoff, delay * 2);
      }
      {
        std::unique_lock lock(impl_->supervisor_mutex);
        if (impl_->supervisor_cv.wait_for(
                lock, delay,
                [this] { return impl_->supervisor_shutdown || impl_->manual_stop; })) {
          break;
        }
        policy = impl_->restart_policy;
      }
      if (!policy.enabled || policy.max_attempts == 0) break;

      std::lock_guard lifecycle_lock(impl_->lifecycle_mutex);
      {
        std::lock_guard lock(impl_->supervisor_mutex);
        if (impl_->supervisor_shutdown || impl_->manual_stop) break;
      }
      {
        std::lock_guard lock(impl_->mutex);
        if (impl_->running) break;
        impl_->ready_once = false;
        impl_->restart_attempts = attempt;
      }
      try {
        (void)start_process_locked(policy.start_timeout, /*preserve_last_exit=*/true);
        std::lock_guard lock(impl_->mutex);
        impl_->ready_once = true;
        impl_->last_started_steady = std::chrono::steady_clock::now();
        impl_->restart =
            SidecarRestartInfo{attempt, policy.max_attempts, false, iso8601_now()};
        break;
      } catch (const std::exception& error) {
        impl_->append_log(std::string("automatic sidecar restart attempt ") +
                          std::to_string(attempt) + "/" +
                          std::to_string(policy.max_attempts) + " failed: " + error.what());
        if (attempt >= policy.max_attempts) {
          std::lock_guard lock(impl_->mutex);
          impl_->restart =
              SidecarRestartInfo{attempt, policy.max_attempts, true, iso8601_now()};
          break;
        }
      } catch (...) {
        impl_->append_log(std::string("automatic sidecar restart attempt ") +
                          std::to_string(attempt) + "/" +
                          std::to_string(policy.max_attempts) + " failed");
        if (attempt >= policy.max_attempts) {
          std::lock_guard lock(impl_->mutex);
          impl_->restart =
              SidecarRestartInfo{attempt, policy.max_attempts, true, iso8601_now()};
          break;
        }
      }
    }
  }
}

SidecarStartResult SidecarClient::start_process_locked(std::chrono::milliseconds timeout,
                                                       bool preserve_last_exit) {
  {
    std::lock_guard lock(impl_->mutex);
    if (impl_->running) {
      return SidecarStartResult{true, impl_->pid, impl_->protocol_version, impl_->agent_version,
                                impl_->entry, impl_->tool_count};
    }
  }
  if (impl_->process_started || impl_->monitor_thread.joinable()) {
    stop_process_locked(std::chrono::milliseconds(3000));
  }

  SidecarLaunch launch;
  {
    std::lock_guard lock(impl_->mutex);
    launch = impl_->launch;
  }
  if (launch.program.empty()) {
    throw SidecarError("The Python Agent sidecar program is not configured");
  }

  {
    std::lock_guard lock(impl_->host_mutex);
    impl_->host_queue.clear();
  }
  if (!preserve_last_exit) {
    std::lock_guard lock(impl_->log_mutex);
    impl_->logs.clear();
    impl_->stderr_partial.clear();
  }

  // Publish `running`/`process_started` only after a child exists. A failed
  // spawn (missing program, CreateProcess failure, invalid UTF-8) therefore
  // leaves the client stopped, with no monitor thread that stop() would wait
  // on forever. Any later failure in thread creation tears the child down via
  // stop_process_locked() before the exception escapes.
  bool spawned = false;
  try {
    spawn_process(launch);
    spawned = true;
    {
      std::lock_guard lock(impl_->mutex);
      impl_->running = true;
      impl_->exited = false;
      if (!preserve_last_exit) impl_->last_exit.reset();
      impl_->host_shutdown = false;
      impl_->process_started = true;
    }
    impl_->monitor_thread = std::thread([this] { impl_->monitor_process(); });
    impl_->stdout_thread = std::thread([this] {
      std::string buffer;
      std::string chunk;
      while (read_stream(true, chunk)) {
        buffer += chunk;
        chunk.clear();
        impl_->process_stdout_buffer(buffer);
      }
      impl_->process_stdout_buffer(buffer);
      if (!buffer.empty() && buffer.back() == '\r') buffer.pop_back();
      impl_->process_frame_line(buffer);
    });
    impl_->stderr_thread = std::thread([this] {
      std::string chunk;
      while (read_stream(false, chunk)) {
        impl_->append_stderr_chunk(chunk);
        chunk.clear();
      }
    });
    impl_->host_workers.reserve(kHostWorkerCount);
    for (std::size_t index = 0; index < kHostWorkerCount; ++index) {
      impl_->host_workers.emplace_back([this] { impl_->host_worker(); });
    }

    const auto initialize = request(
        "initialize",
        {{"protocolVersion", "1.0"}, {"clientVersion", launch.client_version},
         {"dataDir", launch.data_directory}},
        timeout);
    const auto tools = request("tools.list", nlohmann::json::object(), timeout);
    std::size_t tool_count = 0;
    if (tools.is_object() && tools.contains("tools") && tools.at("tools").is_array()) {
      tool_count = tools.at("tools").size();
    }
    {
      std::lock_guard lock(impl_->mutex);
      impl_->protocol_version = initialize.value("protocolVersion", std::string("1.0"));
      impl_->agent_version = initialize.value("agentVersion", std::string());
      impl_->tool_count = tool_count;
    }
  } catch (...) {
    if (spawned) {
      stop_process_locked(std::chrono::milliseconds(3000));
    } else {
      impl_->abort_start();
    }
    throw;
  }
  return status_to_start_result();
}

SidecarStartResult SidecarClient::start(std::chrono::milliseconds timeout) {
  {
    std::lock_guard lock(impl_->supervisor_mutex);
    impl_->manual_stop = false;
    impl_->restart_requested = false;
  }
  std::lock_guard lifecycle_lock(impl_->lifecycle_mutex);
  {
    std::lock_guard lock(impl_->mutex);
    if (impl_->running) {
      return SidecarStartResult{true, impl_->pid, impl_->protocol_version, impl_->agent_version,
                                impl_->entry, impl_->tool_count};
    }
    impl_->ready_once = false;
    impl_->restart_attempts = 0;
    impl_->restart.reset();
  }
  auto result = start_process_locked(timeout, /*preserve_last_exit=*/false);
  {
    std::lock_guard lock(impl_->mutex);
    impl_->ready_once = true;
    impl_->last_started_steady = std::chrono::steady_clock::now();
  }
  return result;
}

SidecarStartResult SidecarClient::ensure_started(std::chrono::milliseconds timeout) {
  {
    std::lock_guard lock(impl_->mutex);
    if (impl_->running) {
      return SidecarStartResult{true, impl_->pid, impl_->protocol_version, impl_->agent_version,
                                impl_->entry, impl_->tool_count};
    }
  }
  return start(timeout);
}

SidecarStartResult SidecarClient::status_to_start_result() const {
  std::lock_guard lock(impl_->mutex);
  return SidecarStartResult{false, impl_->pid, impl_->protocol_version, impl_->agent_version,
                            impl_->entry, impl_->tool_count};
}

void SidecarClient::stop_process_locked(std::chrono::milliseconds timeout) {
  if (!impl_->process_started) {
    // Still join any lingering threads and clear the handles.
    impl_->reset();
    return;
  }
  impl_->close_stdin();

  bool exited = false;
  {
    std::unique_lock lock(impl_->mutex);
    exited = impl_->exited_cv.wait_for(lock, timeout, [this] { return impl_->exited; });
  }
  if (!exited) {
    impl_->terminate_process();
    // The monitor thread normally publishes the exit promptly, but a failed or
    // wedged spawn must never leave stop() blocked forever. After a bounded
    // wait, reset the published process state so stop() and status() agree that
    // nothing is running; cleanup_handles() still runs below.
    std::unique_lock lock(impl_->mutex);
    if (!impl_->exited_cv.wait_for(lock, std::chrono::seconds(5),
                                   [this] { return impl_->exited; })) {
      lock.unlock();
      impl_->force_exited_state();
    }
  }

  {
    std::lock_guard lock(impl_->host_mutex);
    impl_->host_shutdown = true;
  }
  impl_->host_cv.notify_all();

  if (impl_->monitor_thread.joinable()) impl_->monitor_thread.join();
  for (auto& worker : impl_->host_workers) {
    if (worker.joinable()) worker.join();
  }
  impl_->host_workers.clear();
  if (impl_->stdout_thread.joinable()) impl_->stdout_thread.join();
  if (impl_->stderr_thread.joinable()) impl_->stderr_thread.join();
  impl_->cleanup_handles();

  {
    std::lock_guard lock(impl_->mutex);
    impl_->running = false;
    impl_->pid = 0;
  }
}

void SidecarClient::stop(std::chrono::milliseconds timeout) {
  {
    std::lock_guard lock(impl_->supervisor_mutex);
    impl_->manual_stop = true;
    impl_->restart_requested = false;
  }
  impl_->supervisor_cv.notify_all();
  std::lock_guard lifecycle_lock(impl_->lifecycle_mutex);
  {
    std::lock_guard lock(impl_->mutex);
    impl_->ready_once = false;
    impl_->restart_attempts = 0;
    impl_->restart.reset();
  }
  stop_process_locked(timeout);
}

void SidecarClient::cancel_timed_out_run(
    const std::string& method, const std::optional<nlohmann::json>& run_id) noexcept {
  // `agent.run.stop` itself is excluded: if it timed out, retrying it here would
  // recurse forever. A stop frame is a request, not a notification, because the
  // Python sidecar only acts on frames that carry an id.
  if (method == "agent.run.stop" || !run_id.has_value() || !run_id->is_string()) return;
  const auto run = run_id->get<std::string>();
  if (run.empty() || run.size() > 256) return;
  try {
    std::shared_ptr<Impl::PendingRequest> pending_request;
    nlohmann::json frame;
    long long request_id = 0;
    {
      std::lock_guard lock(impl_->mutex);
      if (!impl_->running) return;
      request_id = impl_->next_request_id++;
      pending_request = std::make_shared<Impl::PendingRequest>();
      impl_->pending[request_id] = pending_request;
      frame = {{"jsonrpc", "2.0"},
               {"id", request_id},
               {"method", "agent.run.stop"},
               {"params", {{"runId", run}}}};
    }
    std::string write_error;
    if (!impl_->write_line(frame, write_error)) {
      std::lock_guard lock(impl_->mutex);
      impl_->pending.erase(request_id);
      return;
    }
    // Bounded and best-effort: a sidecar that is already wedged must not delay
    // the caller's timeout error any further.
    std::unique_lock lock(pending_request->mutex);
    (void)pending_request->cv.wait_for(lock, std::chrono::milliseconds(1000),
                                       [&] { return pending_request->done; });
    lock.unlock();
    std::lock_guard state_lock(impl_->mutex);
    impl_->pending.erase(request_id);
  } catch (...) {
    // Cleanup on an error path must never throw a second error.
  }
}

nlohmann::json SidecarClient::request(const std::string& method, nlohmann::json params,
                                      std::chrono::milliseconds timeout) {
  std::shared_ptr<Impl::PendingRequest> pending_request;
  nlohmann::json frame;
  long long request_id = 0;
  // The run a timed-out `agent.run.*` request was working on. Captured before
  // `params` is moved into the frame so the cleanup below can address the same
  // run even after the request has been abandoned here.
  std::optional<nlohmann::json> run_id;
  if (method.rfind("agent.run.", 0) == 0 && params.is_object() &&
      params.contains("runId") && params.at("runId").is_string()) {
    run_id = params.at("runId");
  }
  {
    std::lock_guard lock(impl_->mutex);
    if (!impl_->running) throw SidecarError("The Agent sidecar is not running");
    request_id = impl_->next_request_id++;
    pending_request = std::make_shared<Impl::PendingRequest>();
    impl_->pending[request_id] = pending_request;
    frame = {{"jsonrpc", "2.0"}, {"id", request_id}, {"method", method},
             {"params", std::move(params)}};
  }

  std::string write_error;
  if (!impl_->write_line(frame, write_error)) {
    {
      std::lock_guard lock(impl_->mutex);
      impl_->pending.erase(request_id);
    }
    throw SidecarError(write_error.empty() ? "Could not write to the Agent sidecar"
                                           : write_error);
  }

  std::unique_lock lock(pending_request->mutex);
  if (!pending_request->cv.wait_for(lock, timeout, [&] { return pending_request->done; })) {
    {
      std::lock_guard state_lock(impl_->mutex);
      impl_->pending.erase(request_id);
    }
    // The pending entry is gone and its mutex is released before cleanup, so
    // the stop request can use the normal transport without deadlocking the
    // stdout reader that would answer it.
    lock.unlock();
    cancel_timed_out_run(method, run_id);
    throw SidecarError("The Agent sidecar request timed out");
  }
  if (pending_request->has_error) {
    throw SidecarRpcError(pending_request->error_code, pending_request->error_message);
  }
  return pending_request->result;
}

// --- platform process spawn -------------------------------------------------

void SidecarClient::spawn_process(const SidecarLaunch& launch) {
#ifdef _WIN32
  auto wide = [](const std::string& value) {
    if (value.empty()) return std::wstring();
    const auto length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                                            static_cast<int>(value.size()), nullptr, 0);
    if (length <= 0) throw SidecarError("The Agent sidecar launch path is not valid UTF-8");
    std::wstring result(static_cast<std::size_t>(length), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                            static_cast<int>(value.size()), result.data(), length) <= 0) {
      throw SidecarError("The Agent sidecar launch path is not valid UTF-8");
    }
    return result;
  };

  auto quote = [](const std::wstring& value) {
    if (!value.empty() && value.find_first_of(L" \t") == std::wstring::npos) return value;
    std::wstring quoted = L"\"";
    std::size_t backslashes = 0;
    for (const auto character : value) {
      if (character == L'\\') {
        ++backslashes;
        continue;
      }
      if (character == L'"') {
        quoted.append(backslashes * 2 + 1, L'\\');
        quoted.push_back(L'"');
        backslashes = 0;
        continue;
      }
      quoted.append(backslashes, L'\\');
      backslashes = 0;
      quoted.push_back(character);
    }
    quoted.append(backslashes * 2, L'\\');
    quoted.push_back(L'"');
    return quoted;
  };

  const auto program_wide = wide(launch.program.string());
  std::wstring command_line = quote(program_wide);
  for (const auto& argument : launch.args) {
    command_line.push_back(L' ');
    command_line += quote(wide(argument));
  }

  std::vector<std::wstring> environment;
  auto append_environment = [&environment](const std::wstring& name, const std::wstring& value) {
    environment.push_back(name + L"=" + value);
  };

  // Build a minimal, explicit environment instead of forwarding the desktop
  // host's block: the Agent only needs the loader path and Python settings, and
  // every extra value is supplied by the caller.
  static const wchar_t* const kAllowedProcessNames[] = {
      L"PATH", L"PATHEXT", L"SystemRoot", L"SYSTEMDRIVE", L"WINDIR", L"TEMP", L"TMP",
      L"COMSPEC", L"USERPROFILE", L"HOMEDRIVE", L"HOMEPATH", L"APPDATA", L"LOCALAPPDATA",
      L"PROGRAMDATA", L"PROGRAMFILES", L"PROGRAMFILES(X86)", L"NUMBER_OF_PROCESSORS",
      L"PROCESSOR_ARCHITECTURE", L"OS", L"PYTHONHOME", L"PYTHONUTF8", L"PYTHONIOENCODING",
  };
  for (const auto* name : kAllowedProcessNames) {
    const auto needed = GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0) continue;
    std::wstring value(static_cast<std::size_t>(needed), L'\0');
    const auto written = GetEnvironmentVariableW(name, value.data(), needed);
    if (written == 0 || written >= needed) continue;
    value.resize(written);
    environment.push_back(std::wstring(name) + L"=" + value);
  }
  for (const auto& pair : launch.environment) {
    append_environment(wide(pair.first), wide(pair.second));
  }
  if (!launch.data_directory.empty()) {
    append_environment(L"YUKINAL_DATA_DIR", wide(launch.data_directory));
  }
  append_environment(L"PYTHONUNBUFFERED", L"1");

  // CreateProcess requires the environment block to be sorted by name.
  std::sort(environment.begin(), environment.end(),
            [](const std::wstring& left, const std::wstring& right) {
              const auto left_eq = left.find(L'=');
              const auto right_eq = right.find(L'=');
              const auto left_name = left.substr(0, left_eq);
              const auto right_name = right.substr(0, right_eq);
              const int comparison = _wcsicmp(left_name.c_str(), right_name.c_str());
              return comparison == 0 ? left < right : comparison < 0;
            });

  std::wstring environment_block;
  for (const auto& entry : environment) {
    environment_block += entry;
    environment_block.push_back(L'\0');
  }
  environment_block.push_back(L'\0');

  SECURITY_ATTRIBUTES attributes{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
  HANDLE child_stdin = nullptr;
  HANDLE child_stdout = nullptr;
  HANDLE child_stderr = nullptr;
  HANDLE parent_stdin = nullptr;
  HANDLE parent_stdout = nullptr;
  HANDLE parent_stderr = nullptr;
  if (!CreatePipe(&child_stdin, &parent_stdin, &attributes, 0) ||
      !CreatePipe(&parent_stdout, &child_stdout, &attributes, 0) ||
      !CreatePipe(&parent_stderr, &child_stderr, &attributes, 0)) {
    if (child_stdin != nullptr) CloseHandle(child_stdin);
    if (parent_stdin != nullptr) CloseHandle(parent_stdin);
    if (child_stdout != nullptr) CloseHandle(child_stdout);
    if (parent_stdout != nullptr) CloseHandle(parent_stdout);
    if (child_stderr != nullptr) CloseHandle(child_stderr);
    if (parent_stderr != nullptr) CloseHandle(parent_stderr);
    throw SidecarError("The desktop host could not create the Agent sidecar pipes");
  }
  SetHandleInformation(parent_stdin, HANDLE_FLAG_INHERIT, 0);
  SetHandleInformation(parent_stdout, HANDLE_FLAG_INHERIT, 0);
  SetHandleInformation(parent_stderr, HANDLE_FLAG_INHERIT, 0);

  STARTUPINFOW startup{};
  startup.cb = sizeof(startup);
  startup.dwFlags = STARTF_USESTDHANDLES;
  startup.hStdInput = child_stdin;
  startup.hStdOutput = child_stdout;
  startup.hStdError = child_stderr;
  PROCESS_INFORMATION process_info{};
  std::wstring mutable_command_line = command_line;
  const auto working_directory =
      launch.working_directory.empty() ? std::wstring() : launch.working_directory.wstring();
  const auto created = CreateProcessW(
      program_wide.c_str(), mutable_command_line.data(), nullptr, nullptr, TRUE,
      CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT, environment_block.data(),
      working_directory.empty() ? nullptr : working_directory.c_str(), &startup,
      &process_info);
  CloseHandle(child_stdin);
  CloseHandle(child_stdout);
  CloseHandle(child_stderr);
  if (!created) {
    const auto error = GetLastError();
    CloseHandle(parent_stdin);
    CloseHandle(parent_stdout);
    CloseHandle(parent_stderr);
    throw SidecarError("The desktop host could not start the Python Agent sidecar (error " +
                       std::to_string(error) + ")");
  }
  CloseHandle(process_info.hThread);

  impl_->stdin_write = parent_stdin;
  impl_->stdout_read = parent_stdout;
  impl_->stderr_read = parent_stderr;
  impl_->process = process_info.hProcess;
  impl_->pid = process_info.dwProcessId;
  impl_->entry = launch.program.string();
  impl_->started_at = iso8601_now();
#else
  // Prepare argv, environment, and resolved executable path BEFORE fork().
  // Because `supervisor_thread` is always active in SidecarClient, the process
  // is multithreaded when fork() runs; allocating or calling setenv() in the
  // forked child is async-signal-unsafe and can deadlock on macOS.
  const std::string program_str = launch.program.string();
  const std::string working_dir_str =
      launch.working_directory.empty() ? std::string() : launch.working_directory.string();
  std::string exec_path = program_str;
  if (exec_path.find('/') == std::string::npos) {
    if (const char* path_env = std::getenv("PATH"); path_env != nullptr) {
      std::string_view remaining(path_env);
      while (!remaining.empty()) {
        const auto sep = remaining.find(':');
        const auto dir = sep == std::string_view::npos ? remaining : remaining.substr(0, sep);
        if (!dir.empty()) {
          std::string candidate(dir);
          if (candidate.back() != '/') candidate.push_back('/');
          candidate += program_str;
          if (::access(candidate.c_str(), X_OK) == 0) {
            exec_path = std::move(candidate);
            break;
          }
        }
        if (sep == std::string_view::npos) break;
        remaining.remove_prefix(sep + 1);
      }
    }
  }

  std::vector<std::string> arguments;
  arguments.reserve(1 + launch.args.size());
  arguments.push_back(program_str);
  for (const auto& argument : launch.args) arguments.push_back(argument);
  std::vector<char*> argv;
  argv.reserve(arguments.size() + 1);
  for (auto& argument : arguments) argv.push_back(argument.data());
  argv.push_back(nullptr);

  std::map<std::string, std::string> merged_env;
  if (environ != nullptr) {
    for (char** entry = environ; *entry != nullptr; ++entry) {
      std::string_view item(*entry);
      const auto eq = item.find('=');
      if (eq != std::string_view::npos && eq > 0) {
        merged_env[std::string(item.substr(0, eq))] = std::string(item.substr(eq + 1));
      }
    }
  }
  if (!launch.data_directory.empty()) {
    merged_env["YUKINAL_DATA_DIR"] = launch.data_directory;
  }
  merged_env["PYTHONUNBUFFERED"] = "1";
  for (const auto& pair : launch.environment) {
    merged_env[pair.first] = pair.second;
  }
  std::vector<std::string> env_entries;
  env_entries.reserve(merged_env.size());
  for (const auto& [key, value] : merged_env) {
    env_entries.push_back(key + "=" + value);
  }
  std::vector<char*> envp;
  envp.reserve(env_entries.size() + 1);
  for (auto& entry : env_entries) envp.push_back(entry.data());
  envp.push_back(nullptr);

  int child_stdin[2] = {-1, -1};
  int child_stdout[2] = {-1, -1};
  int child_stderr[2] = {-1, -1};
  int exec_err[2] = {-1, -1};
  auto close_pair = [](int (&fds)[2]) {
    if (fds[0] >= 0) { close(fds[0]); fds[0] = -1; }
    if (fds[1] >= 0) { close(fds[1]); fds[1] = -1; }
  };
  if (pipe(child_stdin) != 0 || pipe(child_stdout) != 0 || pipe(child_stderr) != 0 ||
      pipe(exec_err) != 0) {
    close_pair(child_stdin);
    close_pair(child_stdout);
    close_pair(child_stderr);
    close_pair(exec_err);
    throw SidecarError("The desktop host could not create the Agent sidecar pipes");
  }
  // Keep parent-owned pipe ends out of any unrelated concurrent child process,
  // and close `exec_err[1]` automatically on a successful `execve` so the parent
  // observes EOF (success) vs an errno payload (spawn failure) synchronously.
  (void)fcntl(child_stdin[1], F_SETFD, FD_CLOEXEC);
  (void)fcntl(child_stdout[0], F_SETFD, FD_CLOEXEC);
  (void)fcntl(child_stderr[0], F_SETFD, FD_CLOEXEC);
  (void)fcntl(exec_err[0], F_SETFD, FD_CLOEXEC);
  (void)fcntl(exec_err[1], F_SETFD, FD_CLOEXEC);

  const auto child = fork();
  if (child < 0) {
    close_pair(child_stdin);
    close_pair(child_stdout);
    close_pair(child_stderr);
    close_pair(exec_err);
    throw SidecarError("The desktop host could not fork the Python Agent sidecar");
  }
  if (child == 0) {
    dup2(child_stdin[0], STDIN_FILENO);
    dup2(child_stdout[1], STDOUT_FILENO);
    dup2(child_stderr[1], STDERR_FILENO);
    close(child_stdin[0]);
    close(child_stdin[1]);
    close(child_stdout[0]);
    close(child_stdout[1]);
    close(child_stderr[0]);
    close(child_stderr[1]);
    close(exec_err[0]);
    if (!working_dir_str.empty() && chdir(working_dir_str.c_str()) != 0) {
      const int err = errno;
      (void)::write(exec_err[1], &err, sizeof(err));
      _exit(127);
    }
    execve(exec_path.c_str(), argv.data(), envp.data());
    const int err = errno;
    (void)::write(exec_err[1], &err, sizeof(err));
    _exit(127);
  }
  close(child_stdin[0]);
  close(child_stdout[1]);
  close(child_stderr[1]);
  close(exec_err[1]);
  int child_errno = 0;
  ssize_t err_bytes = 0;
  do {
    err_bytes = ::read(exec_err[0], &child_errno, sizeof(child_errno));
  } while (err_bytes < 0 && errno == EINTR);
  close(exec_err[0]);
  if (err_bytes > 0) {
    close(child_stdin[1]);
    close(child_stdout[0]);
    close(child_stderr[0]);
    int status = 0;
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    throw SidecarError("The desktop host could not start the Python Agent sidecar (errno " +
                       std::to_string(child_errno) + ")");
  }
  impl_->stdin_write = child_stdin[1];
  impl_->stdout_read = child_stdout[0];
  impl_->stderr_read = child_stderr[0];
  impl_->child_pid = child;
  impl_->pid = static_cast<std::uint32_t>(child);
  impl_->entry = program_str;
  impl_->started_at = iso8601_now();
#endif
}

bool SidecarClient::read_stream(bool stdout_stream, std::string& chunk) {
  chunk.clear();
#ifdef _WIN32
  HANDLE handle = nullptr;
  {
    std::lock_guard lock(impl_->io_mutex);
    handle = stdout_stream ? impl_->stdout_read : impl_->stderr_read;
  }
  if (handle == nullptr) return false;
  char buffer[16 * 1024];
  DWORD read = 0;
  if (!ReadFile(handle, buffer, sizeof(buffer), &read, nullptr) || read == 0) return false;
  chunk.assign(buffer, buffer + read);
  return true;
#else
  int descriptor = -1;
  {
    std::lock_guard lock(impl_->io_mutex);
    descriptor = stdout_stream ? impl_->stdout_read : impl_->stderr_read;
  }
  if (descriptor < 0) return false;
  char buffer[16 * 1024];
  const auto read = ::read(descriptor, buffer, sizeof(buffer));
  if (read <= 0) return false;
  chunk.assign(buffer, buffer + read);
  return true;
#endif
}

}  // namespace yukinal::desktop_host
