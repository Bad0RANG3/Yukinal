#include "yukinal/desktop_host/desktop_approval.hpp"

#include "yukinal/desktop_host/content_revision.hpp"

#include <algorithm>
#include <charconv>
#include <chrono>
#include <condition_variable>
#include <ctime>
#include <iomanip>
#include <map>
#include <mutex>
#include <sstream>
#include <unordered_map>
#include <unordered_set>

namespace yukinal::desktop_host {
namespace {

constexpr std::size_t kMaxApprovalIdChars = 256;
constexpr std::size_t kMaxRunIdChars = 256;
constexpr std::size_t kMaxTraceIdChars = 256;
constexpr std::size_t kMaxCallIdChars = 256;
constexpr std::size_t kMaxServerIdChars = 256;
constexpr std::size_t kMaxEnvironmentChars = 64;
constexpr std::size_t kMaxTickets = 256;
// Observations are cheap, but they must stay bounded too: one entry per pending
// sidecar-owned approval, purged on every write and capped with soonest-expiry
// eviction.
constexpr std::size_t kMaxObservedApprovals = 256;
constexpr std::int64_t kMaxApprovalTtlSeconds = 180;

constexpr const char* kToolServerExec = "server.exec";
constexpr const char* kToolDockerRestart = "docker.restart";
constexpr const char* kToolSystemdRestart = "systemd.restart";
constexpr const char* kToolPackageInstall = "package.install";

bool is_sha256_hex(const std::string& value) {
  if (value.size() != 64) return false;
  return std::all_of(value.begin(), value.end(), [](unsigned char byte) {
    return (byte >= '0' && byte <= '9') || (byte >= 'a' && byte <= 'f') ||
           (byte >= 'A' && byte <= 'F');
  });
}

bool parse_fixed_digits(std::string_view value, std::size_t pos, std::size_t count, int& out) {
  if (pos + count > value.size()) return false;
  for (std::size_t i = 0; i < count; ++i) {
    const unsigned char ch = static_cast<unsigned char>(value[pos + i]);
    if (ch < '0' || ch > '9') return false;
  }
  const auto* begin = value.data() + pos;
  const auto* end = begin + count;
  const auto parsed = std::from_chars(begin, end, out);
  return parsed.ec == std::errc{} && parsed.ptr == end;
}

std::optional<std::int64_t> parse_iso8601_utc_seconds(const std::string& value) {
  if (value.size() < 20) return std::nullopt;
  if (value[4] != '-' || value[7] != '-' || value[10] != 'T' ||
      value[13] != ':' || value[16] != ':') {
    return std::nullopt;
  }
  int year = 0, month = 0, day = 0, hour = 0, minute = 0, second = 0;
  if (!parse_fixed_digits(value, 0, 4, year) ||
      !parse_fixed_digits(value, 5, 2, month) ||
      !parse_fixed_digits(value, 8, 2, day) ||
      !parse_fixed_digits(value, 11, 2, hour) ||
      !parse_fixed_digits(value, 14, 2, minute) ||
      !parse_fixed_digits(value, 17, 2, second)) {
    return std::nullopt;
  }
  if (month < 1 || month > 12 || day < 1 || day > 31 ||
      hour < 0 || hour > 23 || minute < 0 || minute > 59 ||
      second < 0 || second > 60) {
    return std::nullopt;
  }
  std::tm utc{};
  utc.tm_year = year - 1900;
  utc.tm_mon = month - 1;
  utc.tm_mday = day;
  utc.tm_hour = hour;
  utc.tm_min = minute;
  utc.tm_sec = second;
#ifdef _WIN32
  const auto seconds = _mkgmtime(&utc);
#else
  const auto seconds = timegm(&utc);
#endif
  if (seconds == static_cast<std::time_t>(-1)) return std::nullopt;
  std::size_t tz_pos = 19;
  if (tz_pos < value.size() && value[tz_pos] == '.') {
    ++tz_pos;
    const std::size_t frac_start = tz_pos;
    while (tz_pos < value.size() &&
           static_cast<unsigned char>(value[tz_pos]) >= '0' &&
           static_cast<unsigned char>(value[tz_pos]) <= '9') {
      ++tz_pos;
    }
    if (tz_pos == frac_start || tz_pos - frac_start > 9) return std::nullopt;
  }
  if (tz_pos >= value.size()) return std::nullopt;
  std::int64_t result = static_cast<std::int64_t>(seconds);
  if (value[tz_pos] == 'Z' || value[tz_pos] == 'z') {
    if (tz_pos + 1 != value.size()) return std::nullopt;
    return result;
  }
  if (value[tz_pos] == '+' || value[tz_pos] == '-') {
    if (tz_pos + 6 != value.size() || value[tz_pos + 3] != ':') return std::nullopt;
    int tz_hours = 0, tz_minutes = 0;
    if (!parse_fixed_digits(value, tz_pos + 1, 2, tz_hours) ||
        !parse_fixed_digits(value, tz_pos + 4, 2, tz_minutes) ||
        tz_hours > 23 || tz_minutes > 59) {
      return std::nullopt;
    }
    const std::int64_t offset = static_cast<std::int64_t>(tz_hours) * 3600 + tz_minutes * 60;
    result += value[tz_pos] == '+' ? -offset : offset;
    return result;
  }
  return std::nullopt;
}

bool json_string_field(const nlohmann::json& value, const char* key, std::string& out) {
  if (!value.is_object() || !value.contains(key) || !value.at(key).is_string()) return false;
  out = value.at(key).get<std::string>();
  return true;
}

bool json_optional_string_field(const nlohmann::json& value, const char* key,
                                std::optional<std::string>& out) {
  if (!value.is_object()) return false;
  const auto found = value.find(key);
  if (found == value.end() || found->is_null()) {
    out.reset();
    return true;
  }
  if (!found->is_string()) return false;
  out = found->get<std::string>();
  return true;
}

bool json_optional_string_list_field(const nlohmann::json& value, const char* key,
                                     std::optional<std::vector<std::string>>& out) {
  if (!value.is_object()) return false;
  const auto found = value.find(key);
  if (found == value.end() || found->is_null()) {
    out.reset();
    return true;
  }
  if (!found->is_array()) return false;
  std::vector<std::string> items;
  for (const auto& item : *found) {
    if (!item.is_string()) return false;
    items.push_back(item.get<std::string>());
  }
  out = std::move(items);
  return true;
}

// The fields every `agent.waiting_approval` carries, host-ticketed or not. The
// two record paths differ in what they do with them, not in what they accept.
struct WaitingApproval {
  std::string approval_id;
  std::string run_id;
  std::string tool_name;
  std::int64_t expires_at = 0;
};

std::optional<WaitingApproval> parse_waiting_approval(const nlohmann::json& params,
                                                      std::int64_t now) {
  if (!params.is_object() || !params.contains("approval") ||
      !params.at("approval").is_object()) {
    return std::nullopt;
  }
  const auto& approval = params.at("approval");
  WaitingApproval parsed;
  std::string event_type;
  std::string approval_run_id;
  std::string expires_at;
  if (!json_string_field(params, "type", event_type) ||
      !json_string_field(params, "runId", parsed.run_id) ||
      !json_string_field(approval, "approvalId", parsed.approval_id) ||
      !json_string_field(approval, "runId", approval_run_id) ||
      !json_string_field(approval, "toolName", parsed.tool_name) ||
      !json_string_field(approval, "expiresAt", expires_at)) {
    return std::nullopt;
  }
  if (event_type != "agent.waiting_approval" || approval_run_id != parsed.run_id ||
      parsed.run_id.empty() || parsed.run_id.size() > kMaxRunIdChars ||
      parsed.approval_id.empty() || parsed.approval_id.size() > kMaxApprovalIdChars) {
    return std::nullopt;
  }
  const auto epoch = parse_iso8601_utc_seconds(expires_at);
  if (!epoch.has_value() || *epoch <= now) return std::nullopt;
  parsed.expires_at = *epoch;
  return parsed;
}

}  // namespace

bool is_host_approval_tool_name(const std::string& tool_name) {
  return tool_name == kToolServerExec || tool_name == kToolDockerRestart ||
         tool_name == kToolSystemdRestart || tool_name == kToolPackageInstall;
}

struct HostApprovalLedger::Impl {
  enum class Phase { Pending, Responding, Approved };

  struct Binding {
    std::string approval_id;
    std::string run_id;
    std::string trace_id;
    std::string call_id;
    std::string tool_name;
    std::string input_fingerprint;
    std::string target_host;
    std::string server_id;
    std::optional<std::string> workspace_id;
    std::string environment;
    // Empty for a conversation ("wish-style") approval; all three are set for a
    // durable-task approval. Comparison is by optional, so the two shapes can
    // never authorize each other's calls.
    std::optional<std::string> task_id;
    std::optional<std::string> plan_id;
    std::optional<std::string> plan_step_id;
    std::optional<std::vector<std::string>> evidence_ids;
    std::int64_t expires_at = 0;

    bool same_request(const Binding& other) const {
      return approval_id == other.approval_id && run_id == other.run_id &&
             trace_id == other.trace_id && call_id == other.call_id &&
             tool_name == other.tool_name &&
             input_fingerprint == other.input_fingerprint &&
             target_host == other.target_host && server_id == other.server_id &&
             workspace_id == other.workspace_id && environment == other.environment &&
             task_id == other.task_id && plan_id == other.plan_id &&
             plan_step_id == other.plan_step_id && evidence_ids == other.evidence_ids;
    }

    bool matches(const ExecutionBinding& request) const {
      return approval_id == request.approval_id && request.run_id == run_id &&
             trace_id == request.trace_id && call_id == request.call_id &&
             tool_name == request.tool_name &&
             is_host_approval_tool_name(request.tool_name) &&
             input_fingerprint == request.input_fingerprint &&
             target_host == request.target_host && request.server_id == server_id &&
             workspace_id == request.workspace_id && environment == request.environment &&
             request.task_id == task_id && request.plan_id == plan_id &&
             request.plan_step_id == plan_step_id && evidence_ids == request.evidence_ids;
    }
  };

  struct Entry {
    Binding binding;
    Phase phase = Phase::Pending;
  };

  // A sidecar-owned approval the host only observed. The host holds no ticket and
  // no admission decision for it; the entry exists so a response to an approval
  // the sidecar really announced keeps forwarding, while an id nobody announced
  // is refused instead of being answered with a success the host never obtained.
  struct Observation {
    std::string run_id;
    std::int64_t expires_at = 0;
  };

  std::mutex mutex;
  std::condition_variable changed;
  std::unordered_map<std::string, Entry> entries;
  std::unordered_map<std::string, Observation> observed;
  std::unordered_set<std::string> retired;
  std::unordered_map<std::string, bool> manual_runs;
  bool auto_capacity_exhausted = false;
};

HostApprovalLedger::HostApprovalLedger() : impl_(std::make_unique<Impl>()) {}
HostApprovalLedger::~HostApprovalLedger() = default;

void HostApprovalLedger::observe_untrusted_result(const std::string& run_id) {
  if (run_id.empty()) return;
  std::lock_guard lock(impl_->mutex);
  // Never evict a tainted run into a newly auto-authorized state.
  if (impl_->manual_runs.size() >= kMaxTickets) impl_->auto_capacity_exhausted = true;
  else impl_->manual_runs[run_id] = true;
}

HostApprovalLedger::UnknownApprovalError::UnknownApprovalError(
    const std::string& approval_id)
    : std::runtime_error("no approval \"" + approval_id +
                         "\" was requested for this run") {}

bool HostApprovalLedger::record_waiting_event(const nlohmann::json& params,
                                              std::int64_t now) {
  if (!params.is_object() || !params.contains("approval") ||
      !params.at("approval").is_object()) {
    throw std::runtime_error("approval event is missing host binding fields");
  }
  const auto& approval = params.at("approval");

  std::string event_type;
  std::string run_id;
  std::string approval_id;
  std::string approval_run_id;
  std::string trace_id;
  std::string call_id;
  std::string tool_name;
  std::string input_fingerprint;
  std::string expires_at;
  if (!json_string_field(params, "type", event_type) ||
      !json_string_field(params, "runId", run_id) ||
      !json_string_field(approval, "approvalId", approval_id) ||
      !json_string_field(approval, "runId", approval_run_id) ||
      !json_string_field(approval, "traceId", trace_id) ||
      !json_string_field(approval, "callId", call_id) ||
      !json_string_field(approval, "toolName", tool_name) ||
      !json_string_field(approval, "inputFingerprint", input_fingerprint) ||
      !json_string_field(approval, "expiresAt", expires_at) ||
      !approval.contains("target") || !approval.at("target").is_object()) {
    throw std::runtime_error("approval event is missing host binding fields");
  }

  const auto& target = approval.at("target");
  std::string target_host;
  std::string environment;
  std::optional<std::string> server_id;
  std::optional<std::string> workspace_id;
  if (!json_string_field(target, "host", target_host) ||
      !json_string_field(target, "environment", environment) ||
      !json_optional_string_field(target, "serverId", server_id) ||
      !json_optional_string_field(target, "workspaceId", workspace_id)) {
    throw std::runtime_error("approval event is missing host binding fields");
  }

  if (event_type != "agent.waiting_approval" || !is_host_approval_tool_name(tool_name) ||
      approval_run_id != run_id || run_id.empty() || run_id.size() > kMaxRunIdChars ||
      approval_id.empty() || approval_id.size() > kMaxApprovalIdChars ||
      trace_id.empty() || trace_id.size() > kMaxTraceIdChars || call_id.empty() ||
      call_id.size() > kMaxCallIdChars || !is_sha256_hex(input_fingerprint) ||
      target_host != "remote" ||
      !server_id.has_value() || !server_id->starts_with("srv_") ||
      server_id->size() > kMaxServerIdChars || environment.empty() ||
      environment.size() > kMaxEnvironmentChars) {
    throw std::runtime_error(
        "approval event does not describe a supported host action binding");
  }

  // A durable-task approval binds all three identifiers; a conversation approval
  // ("wish-style" operation) binds none. A partial set is refused: it would blur
  // which shape the ticket is and let a task call consume a chat ticket.
  std::optional<std::string> task_id;
  std::optional<std::string> plan_id;
  std::optional<std::string> plan_step_id;
  const bool has_task = json_optional_string_field(params, "taskId", task_id) &&
                        task_id.has_value() && !task_id->empty();
  const bool has_plan = json_optional_string_field(approval, "planId", plan_id) &&
                        plan_id.has_value() && !plan_id->empty();
  const bool has_step = json_optional_string_field(approval, "planStepId", plan_step_id) &&
                        plan_step_id.has_value() && !plan_step_id->empty();
  if (has_task || plan_id.has_value() || plan_step_id.has_value()) {
    if (!(has_task && has_plan && has_step)) {
      throw std::runtime_error(
          "host action approval has a partial task binding; task, plan and step must be "
          "present together or absent together");
    }
  } else {
    task_id.reset();
    plan_id.reset();
    plan_step_id.reset();
  }

  const auto expires_at_epoch = parse_iso8601_utc_seconds(expires_at);
  if (!expires_at_epoch.has_value()) {
    throw std::runtime_error("host action approval expiry is invalid");
  }
  if (*expires_at_epoch <= now ||
      *expires_at_epoch - now > kMaxApprovalTtlSeconds) {
    throw std::runtime_error(
        "host action approval is expired or exceeds the host TTL limit");
  }

  // The sidecar fingerprint includes Python authorization context. Tickets bind
  // to the exact host-tool input instead, with the canonical JSON fingerprint the
  // host recomputes before dispatch.
  const auto host_input = approval.find("hostInput");
  if (host_input == approval.end() || !host_input->is_object()) {
    throw std::runtime_error("host action approval is missing its exact host input");
  }
  const std::string host_input_fingerprint = content_revision_hex(host_input->dump());

  std::optional<std::vector<std::string>> evidence_ids;
  if (!json_optional_string_list_field(approval, "evidenceIds", evidence_ids)) {
    throw std::runtime_error("approval event is missing host binding fields");
  }

  Impl::Binding binding;
  binding.approval_id = approval_id;
  binding.run_id = run_id;
  binding.trace_id = trace_id;
  binding.call_id = call_id;
  binding.tool_name = tool_name;
  binding.input_fingerprint = host_input_fingerprint;
  binding.target_host = target_host;
  binding.server_id = *server_id;
  binding.workspace_id = workspace_id;
  binding.environment = environment;
  binding.task_id = task_id;
  binding.plan_id = plan_id;
  binding.plan_step_id = plan_step_id;
  binding.evidence_ids = std::move(evidence_ids);
  binding.expires_at = *expires_at_epoch;

  std::lock_guard lock(impl_->mutex);
  for (auto entry = impl_->entries.begin(); entry != impl_->entries.end();) {
    if (entry->second.binding.expires_at <= now) {
      impl_->retired.insert(entry->first);
      entry = impl_->entries.erase(entry);
    } else {
      ++entry;
    }
  }
  if (impl_->retired.count(binding.approval_id) || impl_->retired.size() >= 65536) {
    throw std::runtime_error("approval ticket has been retired; a fresh approval is required");
  }
  if (const auto existing = impl_->entries.find(binding.approval_id);
      existing != impl_->entries.end()) {
    if (!existing->second.binding.same_request(binding)) {
      throw std::runtime_error("approval id is already bound to another host action");
    }
    if (existing->second.phase != Impl::Phase::Pending) {
      throw std::runtime_error("approval request is already being answered");
    }
    // Recovery cannot turn the original approval into a longer-lived grant.
    existing->second.binding.expires_at = std::min(existing->second.binding.expires_at, binding.expires_at);
    return true;
  }
  if (impl_->entries.size() >= kMaxTickets) {
    throw std::runtime_error("host action approval ledger is full");
  }
  const std::string key = binding.approval_id;
  impl_->entries.emplace(key, Impl::Entry{std::move(binding)});
  return true;
}

bool HostApprovalLedger::record_auto_approved_event(const nlohmann::json& params,
                                                    std::int64_t now) {
  // Same well-formedness checks as a pending host action, plus the explicit
  // auto-approval marker from the sidecar. Anything else keeps the normal path.
  if (!params.is_object() || !params.contains("approval") ||
      !params.at("approval").is_object() ||
      params.at("approval").value("autoApproved", false) != true) {
    return false;
  }
  if (!record_waiting_event(params, now)) return false;
  const auto approval_id = params.at("approval").value("approvalId", std::string());
  std::lock_guard lock(impl_->mutex);
  const auto found = impl_->entries.find(approval_id);
  if (found == impl_->entries.end()) return false;
  if (impl_->auto_capacity_exhausted || impl_->manual_runs.count(found->second.binding.run_id)) return false;
  if (found->second.phase != Impl::Phase::Pending) {
    throw std::runtime_error("auto-approved action is already being answered");
  }
  found->second.phase = Impl::Phase::Approved;
  // An automatic change may only be followed by confirmation reads. A later
  // change needs a fresh human decision, even before output events arrive.
  if (impl_->manual_runs.size() >= kMaxTickets) impl_->auto_capacity_exhausted = true;
  else impl_->manual_runs[found->second.binding.run_id] = true;
  impl_->changed.notify_all();
  return true;
}

bool HostApprovalLedger::record_sidecar_approval(const nlohmann::json& params,
                                                 std::int64_t now) {
  const auto parsed = parse_waiting_approval(params, now);
  if (!parsed.has_value()) return false;
  // A host action approval is the ticket path's business: recording it here too
  // would let a torn-down ticket fall back to "observed" and keep forwarding.
  if (is_host_approval_tool_name(parsed->tool_name)) return false;

  std::lock_guard lock(impl_->mutex);
  for (auto entry = impl_->observed.begin(); entry != impl_->observed.end();) {
    if (entry->second.expires_at <= now) {
      impl_->retired.insert(entry->first);
      entry = impl_->observed.erase(entry);
    } else {
      ++entry;
    }
  }
  if (impl_->retired.count(parsed->approval_id) || impl_->retired.size() >= 65536) {
    throw std::runtime_error("approval observation has expired; a fresh approval is required");
  }
  if (const auto existing = impl_->observed.find(parsed->approval_id);
      existing != impl_->observed.end()) {
    if (existing->second.run_id != parsed->run_id) {
      throw std::runtime_error("approval observation is bound to another run");
    }
    // A repeated observation cannot extend an approval's original lifetime.
    existing->second.run_id = parsed->run_id;
    existing->second.expires_at = std::min(existing->second.expires_at, parsed->expires_at);
    return true;
  }
  if (impl_->observed.size() >= kMaxObservedApprovals) {
    // Bounded and evictable: unlike a ticket, dropping the oldest observation
    // can only turn a forwardable response back into a refusal, which fails
    // closed. Evict the soonest expiry.
    auto oldest = impl_->observed.begin();
    for (auto entry = impl_->observed.begin(); entry != impl_->observed.end(); ++entry) {
      if (entry->second.expires_at < oldest->second.expires_at) oldest = entry;
    }
    impl_->retired.insert(oldest->first);
    impl_->observed.erase(oldest);
  }
  impl_->observed.emplace(parsed->approval_id,
                          Impl::Observation{parsed->run_id, parsed->expires_at});
  return true;
}

std::optional<HostApprovalLedger::ResponseToken> HostApprovalLedger::begin_response(
    const std::string& approval_id, const std::string& run_id,
    const std::string& decision, std::int64_t now) {
  std::lock_guard lock(impl_->mutex);
  const auto found = impl_->entries.find(approval_id);
  if (found == impl_->entries.end()) {
    const auto observed = impl_->observed.find(approval_id);
    if (observed != impl_->observed.end() && observed->second.expires_at > now) {
      if (observed->second.run_id != run_id) {
        throw std::runtime_error("approval observation run id does not match");
      }
      // The sidecar owns this approval; it holds the only admission future. The
      // host acknowledges nothing it did not mint, so the response keeps
      // forwarding and the sidecar's own answer is the user-visible result.
      return std::nullopt;
    }
    if (observed != impl_->observed.end()) {
      impl_->retired.insert(observed->first);
      impl_->observed.erase(observed);
    }
    throw UnknownApprovalError(approval_id);
  }
  auto& entry = found->second;
  if (entry.binding.expires_at <= now) {
    impl_->retired.insert(found->first);
    impl_->entries.erase(found);
    throw std::runtime_error("host action approval has expired");
  }
  if (entry.binding.run_id != run_id) {
    throw std::runtime_error("host action approval run id does not match");
  }
  if (entry.phase != Impl::Phase::Pending) {
    throw std::runtime_error("host action approval was already answered");
  }
  bool approve_once = false;
  if (decision == "approve_once") {
    approve_once = true;
  } else if (decision == "reject") {
    approve_once = false;
  } else if (decision == "approve_session") {
    throw std::runtime_error(
        "host action approvals are per call and cannot be session grants");
  } else {
    throw std::runtime_error("approval decision is invalid");
  }
  entry.phase = Impl::Phase::Responding;
  return ResponseToken{approval_id, approve_once};
}

void HostApprovalLedger::finish_response(const ResponseToken& token, bool accepted,
                                         std::int64_t now) {
  std::lock_guard lock(impl_->mutex);
  const auto found = impl_->entries.find(token.approval_id);
  if (found == impl_->entries.end()) return;
  auto& entry = found->second;
  if (entry.phase != Impl::Phase::Responding) {
    throw std::runtime_error("host action approval response is no longer active");
  }
  const bool approved =
      accepted && token.approve_once && entry.binding.expires_at > now;
  if (approved) {
    entry.phase = Impl::Phase::Approved;
  } else {
    impl_->retired.insert(found->first);
    impl_->entries.erase(found);
  }
  impl_->changed.notify_all();
}

std::optional<HostApprovalLedger::TicketError> HostApprovalLedger::consume(
    const ExecutionBinding& request, const std::function<std::int64_t()>& now,
    std::chrono::milliseconds wait, std::int64_t* expires_at) {
  std::unique_lock lock(impl_->mutex);
  // The wait is bounded by wall-clock arithmetic against `wait` (the host TTL by
  // default), not by the number of wake-ups: a ticket parked in Responding can
  // pin one of the four host workers for at most that long, and no live ticket
  // outlives its own deadline inside a single bounded wait.
  const auto deadline = std::chrono::steady_clock::now() + wait;
  for (;;) {
    const auto found = impl_->entries.find(request.approval_id);
    if (found == impl_->entries.end()) return TicketError::Missing;
    auto& entry = found->second;
    if (entry.binding.expires_at <= now()) {
      impl_->retired.insert(found->first);
      impl_->entries.erase(found);
      return TicketError::Expired;
    }
    switch (entry.phase) {
      case Impl::Phase::Pending:
        return TicketError::NotApproved;
      case Impl::Phase::Responding: {
        const auto remaining = deadline - std::chrono::steady_clock::now();
        if (remaining <= std::chrono::milliseconds::zero()) {
          // Nobody answered in time. Burn the ticket instead of leaving an
          // unanswerable request behind, and report expiry so the caller fails
          // closed with the same user-visible error as a ticket that timed out.
          impl_->retired.insert(found->first);
          impl_->entries.erase(found);
          impl_->changed.notify_all();
          return TicketError::Expired;
        }
        // Wake at least once a second so a ticket that expires while parked is
        // noticed, but never past the bound.
        const auto tick =
            std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                std::chrono::seconds(1));
        impl_->changed.wait_for(lock, std::min(remaining, tick));
        continue;
      }
      case Impl::Phase::Approved: {
        const bool matched = entry.binding.matches(request);
        if (matched && expires_at != nullptr) *expires_at = entry.binding.expires_at;
        impl_->retired.insert(found->first);
        impl_->entries.erase(found);
        return matched ? std::nullopt
                       : std::optional<TicketError>(TicketError::Mismatch);
      }
    }
  }
}

}  // namespace yukinal::desktop_host
