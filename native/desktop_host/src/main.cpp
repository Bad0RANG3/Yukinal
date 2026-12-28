#include <nlohmann/json.hpp>
#include <httplib.h>
#include <webview/webview.h>

#include <atomic>
#include <csignal>
#include <condition_variable>
#include <filesystem>
#include <functional>
#include <mutex>
#include <iostream>
#include <memory>
#include <optional>
#include <regex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#ifdef _WIN32
#include <shellapi.h>
#include <shobjidl.h>
#include <windows.h>
#endif

#include "yukinal/desktop_host/ipc_router.hpp"
#include "yukinal/desktop_host/ipc_dispatcher.hpp"
#include "yukinal/desktop_host/database.hpp"
#ifdef _WIN32
#include "yukinal/desktop_host/windows_resources.h"
#endif
#ifdef _WIN32
#include "yukinal/desktop_host/windows_window_frame.hpp"
#endif

namespace {

struct Options {
  std::optional<std::string> dev_url;
  std::optional<std::filesystem::path> ui_directory;
  std::optional<std::filesystem::path> data_directory;
  bool self_check = false;
  bool help = false;
};

struct WindowEventLifetime {
  std::mutex mutex;
  std::atomic_bool alive{true};
};

struct ScheduleClockControl {
  std::atomic_bool stop_requested{false};
  std::mutex mutex;
  std::condition_variable wake;

  void request_stop() {
    stop_requested.store(true);
    wake.notify_all();
  }
};

struct BridgeContext {
  webview_t view = nullptr;
  std::shared_ptr<WindowEventLifetime> lifetime;
  std::shared_ptr<std::atomic_bool> window_alive = std::make_shared<std::atomic_bool>(true);
  std::shared_ptr<yukinal::desktop_host::IpcRouter> shared_router;
  yukinal::desktop_host::IpcRouter& router;
  std::shared_ptr<yukinal::desktop_host::IpcDispatcher> dispatcher;
  std::shared_ptr<ScheduleClockControl> schedule_clock_control =
      std::make_shared<ScheduleClockControl>();
  std::thread schedule_clock;
  std::shared_ptr<yukinal::desktop_host::IpcReplyTarget> replies;
  std::function<yukinal::desktop_host::IpcReply(const nlohmann::json&)> open_workpage;
#ifdef _WIN32
  WNDPROC previous_proc = nullptr;
  bool auxiliary = false;
  bool pinned = false;
  std::string workpage_key;
#endif

  explicit BridgeContext(yukinal::desktop_host::DesktopDatabase& database)
      : lifetime(std::make_shared<WindowEventLifetime>()),
        shared_router(std::make_shared<yukinal::desktop_host::IpcRouter>(&database)), router(*shared_router),
        dispatcher(std::make_shared<yukinal::desktop_host::IpcDispatcher>(
            [retained = shared_router](const std::string& method, nlohmann::json params) {
              if (method == "__watch_tick") return retained->poll_schedules();
              return retained->invoke(method, std::move(params));
            })) {}
  BridgeContext(std::shared_ptr<yukinal::desktop_host::IpcRouter> shared,
                std::shared_ptr<WindowEventLifetime> window_lifetime,
                std::shared_ptr<yukinal::desktop_host::IpcDispatcher> shared_dispatcher)
      : lifetime(std::move(window_lifetime)), shared_router(std::move(shared)), router(*shared_router),
        dispatcher(std::move(shared_dispatcher)) {}

  bool active() const { return lifetime->alive.load() && window_alive->load(); }

  void stop_schedule_clock() {
    schedule_clock_control->request_stop();
    if (schedule_clock.joinable()) schedule_clock.join();
  }

  void initialize_replies() {
    const auto current = view;
    replies = std::make_shared<yukinal::desktop_host::IpcReplyTarget>(
        [current](yukinal::desktop_host::IpcReplyTarget::UiTask task) {
          auto* pending = new yukinal::desktop_host::IpcReplyTarget::UiTask(std::move(task));
          const auto result = webview_dispatch(current, [](webview_t, void* value) {
            std::unique_ptr<yukinal::desktop_host::IpcReplyTarget::UiTask> queued(
                static_cast<yukinal::desktop_host::IpcReplyTarget::UiTask*>(value));
            (*queued)();
          }, pending);
          if (result != WEBVIEW_ERROR_OK) delete pending;
          return result == WEBVIEW_ERROR_OK;
        },
        [current](const std::string& id, bool ok, const std::string& serialized) {
          webview_return(current, id.c_str(), ok ? 0 : 1, serialized.c_str());
        });
  }

  void publish_event(const std::string& event, const nlohmann::json& payload) {
    if (!active() || router.subscribers(event).empty()) return;
    const auto envelope = nlohmann::json{{"event", event}, {"payload", payload}}.dump();
    const auto script = "(()=>{const e=JSON.parse(" + nlohmann::json(envelope).dump() +
                        ");window.__YUKINAL_HOST__?.dispatchEvent(e.event,e.payload)})();";
    struct PendingEvent {
      std::string script;
      std::shared_ptr<WindowEventLifetime> lifetime;
      std::shared_ptr<std::atomic_bool> window_alive;
    };
    auto* pending = new PendingEvent{script, lifetime, window_alive};
    const auto dispatched = webview_dispatch(
        view,
        [](webview_t current, void* value) {
          std::unique_ptr<PendingEvent> queued(static_cast<PendingEvent*>(value));
          // WebView destruction drains queued callbacks after releasing its browser.
          // Keep the gate alive independently of the BridgeContext and skip eval.
          if (!queued->lifetime->alive.load() || !queued->window_alive->load()) return;
          webview_eval(current, queued->script.c_str());
        },
        pending);
    if (dispatched != WEBVIEW_ERROR_OK) delete pending;
  }
};

void destroy_bridge_window(BridgeContext& context) {
  {
    std::lock_guard lock(context.lifetime->mutex);
    context.window_alive->store(false);
  }
  if (context.replies) context.replies->close();
  if (context.view) webview_destroy(context.view);
  context.view = nullptr;
}

std::vector<std::unique_ptr<BridgeContext>> retire_auxiliary_windows(
    BridgeContext& context, std::vector<std::unique_ptr<BridgeContext>>& auxiliary_windows) {
  context.lifetime->alive.store(false);
  context.stop_schedule_clock();
  context.dispatcher->close();
  if (context.replies) context.replies->close();
  context.router.set_event_sink({});
  std::lock_guard lock(context.lifetime->mutex);
  std::vector<std::unique_ptr<BridgeContext>> retired;
  retired.swap(auxiliary_windows);
  for (const auto& child : retired) {
    child->window_alive->store(false);
    if (child->replies) child->replies->close();
  }
  return retired;
}

#ifdef _WIN32
void set_yukinal_window_icon(webview_t view) {
  const auto window = static_cast<HWND>(webview_get_window(view));
  if (!window || !IsWindow(window)) return;

  const auto module = GetModuleHandleW(nullptr);
  static const auto small_icon = reinterpret_cast<HICON>(LoadImageW(
      module, MAKEINTRESOURCEW(YUKINAL_DESKTOP_ICON_RESOURCE), IMAGE_ICON,
      GetSystemMetrics(SM_CXSMICON), GetSystemMetrics(SM_CYSMICON), LR_DEFAULTCOLOR));
  static const auto large_icon = reinterpret_cast<HICON>(LoadImageW(
      module, MAKEINTRESOURCEW(YUKINAL_DESKTOP_ICON_RESOURCE), IMAGE_ICON,
      GetSystemMetrics(SM_CXICON), GetSystemMetrics(SM_CYICON), LR_DEFAULTCOLOR));
  if (small_icon) SendMessageW(window, WM_SETICON, ICON_SMALL, reinterpret_cast<LPARAM>(small_icon));
  if (large_icon) SendMessageW(window, WM_SETICON, ICON_BIG, reinterpret_cast<LPARAM>(large_icon));
}

LRESULT CALLBACK workpage_window_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
  auto* context = reinterpret_cast<BridgeContext*>(GetPropW(window, L"YukinalBridgeContext"));
  if (!context || !context->previous_proc) return DefWindowProcW(window, message, wparam, lparam);
  if (message == WM_CLOSE) {
    if (context->auxiliary) {
      // Closing a view preserves its terminal and running operations until app exit.
      ShowWindow(window, SW_HIDE);
      return 0;
    }
    context->lifetime->alive.store(false);
    context->dispatcher->close();
    if (context->replies) context->replies->close();
    webview_terminate(context->view);
  }
  return CallWindowProcW(context->previous_proc, window, message, wparam, lparam);
}
void install_workpage_lifecycle(BridgeContext& context) {
  const auto window = static_cast<HWND>(webview_get_window(context.view));
  SetPropW(window, L"YukinalBridgeContext", &context);
  context.previous_proc = reinterpret_cast<WNDPROC>(SetWindowLongPtrW(window, GWLP_WNDPROC,
      reinterpret_cast<LONG_PTR>(workpage_window_proc)));
}
void uninstall_workpage_lifecycle(BridgeContext& context) {
  const auto window = static_cast<HWND>(webview_get_window(context.view));
  if (window && IsWindow(window)) {
    if (context.previous_proc) SetWindowLongPtrW(window, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(context.previous_proc));
    RemovePropW(window, L"YukinalBridgeContext");
  }
  context.previous_proc = nullptr;
}
#endif

// Declared after the window list so every exit path closes callback gates before
// that list or the router owner can be destroyed, including setup exceptions.
class BridgeSessionCleanup {
 public:
  BridgeSessionCleanup(BridgeContext& context,
                       std::vector<std::unique_ptr<BridgeContext>>& windows)
      : context_(context), windows_(windows) {}
  ~BridgeSessionCleanup() { close(); }
  void close() {
    if (closed_) return;
    closed_ = true;
    auto retired = retire_auxiliary_windows(context_, windows_);
    // WebView destruction may pump callbacks; keep their contexts alive and do
    // not hold the event mutex across that reentrant drain.
    for (auto& child : retired) {
#ifdef _WIN32
      if (child->view) uninstall_workpage_lifecycle(*child);
#endif
      destroy_bridge_window(*child);
    }
#ifdef _WIN32
    if (context_.view) {
      uninstall_workpage_lifecycle(context_);
      yukinal::desktop_host::uninstall_fused_frame(context_.view);
    }
#endif
    destroy_bridge_window(context_);
    // Running jobs own the router until their existing deadlines finish. The
    // visible windows are already gone; no stale UI result can be delivered.
    context_.dispatcher->join();
  }
 private:
  BridgeContext& context_;
  std::vector<std::unique_ptr<BridgeContext>>& windows_;
  bool closed_ = false;
};

class UiServer {
 public:
  UiServer() = default;
  UiServer(const UiServer&) = delete;
  UiServer& operator=(const UiServer&) = delete;

  ~UiServer() {
    server_.stop();
    if (thread_.joinable()) thread_.join();
  }

  bool start(const std::filesystem::path& root) {
    const auto root_bytes = root.generic_u8string();
    const std::string root_utf8(root_bytes.begin(), root_bytes.end());
    if (!server_.set_mount_point("/", root_utf8)) return false;

    server_.set_default_headers({
        {"X-Content-Type-Options", "nosniff"},
        {"Referrer-Policy", "no-referrer"},
        {"Cross-Origin-Resource-Policy", "same-origin"},
        {"Content-Security-Policy",
         "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
         "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
         "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"},
    });

    server_.set_pre_routing_handler([this](const httplib::Request& request,
                                           httplib::Response& response) {
      const auto expected_host = "127.0.0.1:" + std::to_string(port_);
      const auto origin = request.get_header_value("Origin");
      const auto expected_origin = "http://" + expected_host;
      if (request.get_header_value("Host") != expected_host ||
          (!origin.empty() && origin != expected_origin)) {
        response.status = 403;
        return httplib::Server::HandlerResponse::Handled;
      }
      if (request.method != "GET" && request.method != "HEAD") {
        response.status = 405;
        response.set_header("Allow", "GET, HEAD");
        return httplib::Server::HandlerResponse::Handled;
      }
      return httplib::Server::HandlerResponse::Unhandled;
    });

    port_ = server_.bind_to_any_port("127.0.0.1");
    if (port_ <= 0) return false;
    thread_ = std::thread([this] { (void)server_.listen_after_bind(); });
    server_.wait_until_ready();
    return true;
  }

  std::string url() const {
    return "http://127.0.0.1:" + std::to_string(port_) + "/";
  }

 private:
  httplib::Server server_;
  std::thread thread_;
  int port_ = 0;
};

std::optional<Options> parse_options(const std::vector<std::string>& arguments) {
  Options options;
  for (size_t index = 1; index < arguments.size(); ++index) {
    if (arguments[index] == "--dev-url" && index + 1 < arguments.size()) {
      options.dev_url = arguments[++index];
    } else if (arguments[index] == "--ui-dir" && index + 1 < arguments.size()) {
      options.ui_directory = std::filesystem::u8path(arguments[++index]);
    } else if (arguments[index] == "--data-dir" && index + 1 < arguments.size()) {
      options.data_directory = std::filesystem::u8path(arguments[++index]);
    } else if (arguments[index] == "--self-check") {
      options.self_check = true;
    } else if (arguments[index] == "--help") {
      options.help = true;
    } else {
      return std::nullopt;
    }
  }
  return options;
}

bool valid_dev_url(const std::string& value) {
  static const std::regex pattern(R"(^http://127\.0\.0\.1:[1-9][0-9]{0,4}/?(\?fixture=1)?$)");
  if (!std::regex_match(value, pattern)) return false;
  const auto colon = value.rfind(':');
  try {
    const auto port = std::stoi(value.substr(colon + 1));
    return port <= 65535;
  } catch (...) {
    return false;
  }
}

std::optional<std::string> resolve_ui_url(const Options& options, UiServer& ui_server) {
  if (options.dev_url.has_value() == options.ui_directory.has_value()) return std::nullopt;
  if (options.dev_url) {
    if (!valid_dev_url(*options.dev_url)) return std::nullopt;
    return *options.dev_url;
  }
  std::error_code error;
  const auto root = std::filesystem::weakly_canonical(*options.ui_directory, error);
  if (error || !std::filesystem::is_directory(root, error) || error) return std::nullopt;
  const auto index = root / "index.html";
  if (!std::filesystem::is_regular_file(index, error) || error) return std::nullopt;
  if (!ui_server.start(root)) return std::nullopt;
  return ui_server.url();
}

void rpc_handler(const char* id, const char* request, void* context_pointer) {
  using yukinal::desktop_host::IpcDispatchRoute;
  using yukinal::desktop_host::IpcDispatcher;
  using yukinal::desktop_host::IpcReply;
  using yukinal::desktop_host::IpcSubmitResult;
  auto& context = *static_cast<BridgeContext*>(context_pointer);
  if (!context.active() || !context.replies || id == nullptr) return;
  // Neither a worker nor a deferred UI callback captures BridgeContext/view
  // ownership. The per-window reply target is closed before WebView destruction.
  const auto finish = [target = context.replies, request_id = std::string(id)](IpcReply result) {
    (void)target->complete(request_id, std::move(result));
  };
  try {
    const auto request_bytes = request ? std::char_traits<char>::length(request) : 0;
    if (request == nullptr || request_bytes > 24 * 1024 * 1024) {
      finish({false, {{"code", "INVALID_REQUEST"}, {"message", "Desktop IPC request is invalid"}}});
      return;
    }
    auto arguments = nlohmann::json::parse(request);
    if (!arguments.is_array() || arguments.size() != 2 || !arguments[0].is_string()) {
      finish({false, {{"code", "INVALID_REQUEST"}, {"message", "Desktop IPC request is invalid"}}});
      return;
    }
    const auto method = arguments[0].get<std::string>();
    if (IpcDispatcher::route(method) != IpcDispatchRoute::ui_thread) {
      const auto submitted = context.dispatcher->submit(
          method, std::move(arguments[1]), finish, request_bytes);
      if (submitted == IpcSubmitResult::accepted) return;
      const bool closing = submitted == IpcSubmitResult::closed;
      const auto message = closing ? "应用正在关闭" :
          "当前操作较多，请稍后重试";
      finish({false, {{"code", closing ? "SHUTTING_DOWN" : "BUSY"}, {"message", message}}});
      return;
    }
#ifdef _WIN32
    if (method == "__shell.pin" && context.auxiliary) {
      const auto& params = arguments[1];
      if (!params.is_object() || params.size() != 1 || !params.contains("pinned") || !params["pinned"].is_boolean()) {
        finish({false, {{"code", "INVALID_PARAMS"}, {"message", "Pin requires a boolean"}}});
        return;
      }
      const bool pinned = params["pinned"].get<bool>();
      const bool changed = SetWindowPos(static_cast<HWND>(webview_get_window(context.view)),
          pinned ? HWND_TOPMOST : HWND_NOTOPMOST, 0, 0, 0, 0,
          SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE) != FALSE;
      if (!changed) {
        finish({false, {{"code", "WINDOW_ERROR"}, {"message", "Could not change window pin state"}}});
        return;
      }
      context.pinned = pinned;
      finish({true, {{"pinned", pinned}}});
      return;
    }
    const auto result = method == "__shell.open_workpage" && context.open_workpage
        ? context.open_workpage(arguments[1])
        : method == "__shell.hide" && context.auxiliary
        ? (ShowWindow(static_cast<HWND>(webview_get_window(context.view)), SW_HIDE),
            IpcReply{true, {{"hidden", true}}})
        : method == "__shell.update_context"
        ? yukinal::desktop_host::update_shell_context(context.view, arguments[1])
        : method == "__shell.update_surface"
        ? yukinal::desktop_host::update_caption_surface(context.view, arguments[1])
        : context.router.invoke(method, std::move(arguments[1]));
#else
    const auto result = context.router.invoke(method, std::move(arguments[1]));
#endif
    finish(result);
  } catch (const nlohmann::json::exception&) {
    finish({false, {{"code", "INVALID_REQUEST"}, {"message", "Desktop IPC request is invalid"}}});
  } catch (...) {
    finish({false, {{"code", "INTERNAL_ERROR"}, {"message", "Desktop IPC request failed"}}});
  }
}

constexpr const char* kHostBridge = R"JS(
(() => {
  if (window.top !== window) return;
  const subscriptions = new Map();
  const nativeCall = (method, params) => window.yukinalNativeInvoke(method, params);
  // The message keeps the code as a suffix so existing logs stay readable, and
  // the code also travels as `error.code`. Without that property the UI can only
  // read a sentence: every SSH failure used to look like the same event.
  const withCode = (code, message, fallback) => {
    const error = new Error(`${message} ${code ? `(${code})` : ""}`.trim());
    if (code) error.code = code;
    return error;
  };
  const check = (result) => {
    if (result && typeof result.code === "string" && typeof result.message === "string") {
      throw withCode(result.code, result.message);
    }
    return result;
  };
  const normalizeError = (error, fallback) => {
    if (error instanceof Error) return error;
    if (error && typeof error.code === "string" && typeof error.message === "string") {
      return withCode(error.code, error.message);
    }
    return new Error(fallback);
  };
  window.__YUKINAL_HOST__ = {
    invoke: (command, params = {}) => nativeCall(command, params).then(check).catch((error) => {
      throw normalizeError(error, "The C++ desktop host rejected the request");
    }),
    listen: (event, handler) => {
      const token = crypto.randomUUID();
      let handlers = subscriptions.get(event);
      if (!handlers) subscriptions.set(event, handlers = new Map());
      handlers.set(token, handler);
      return nativeCall("__events.subscribe", { event, token }).then(() => {
        let stopped = false;
        return () => {
          if (stopped) return;
          stopped = true;
          handlers.delete(token);
          if (handlers.size === 0) subscriptions.delete(event);
          void nativeCall("__events.unsubscribe", { event, token });
        };
      }).catch((error) => {
        handlers.delete(token);
        if (handlers.size === 0) subscriptions.delete(event);
        throw error;
      });
    },
    openUrl: (url) => nativeCall("shell.open_url", { url }).then(check).catch((error) => {
      throw normalizeError(error, "The C++ desktop host could not open the URL");
    }),
    dispatchEvent: (event, payload) => {
      for (const handler of subscriptions.get(event)?.values() ?? []) {
        try { handler(payload); } catch (error) { console.error("desktop event handler failed", error); }
      }
    },
  };
})();
)JS";

int run(const std::vector<std::string>& arguments) {
  const auto options = parse_options(arguments);
  if (!options) return 2;
  if (options->help) return 0;
  if (options->self_check) {
    yukinal::desktop_host::IpcRouter router;
    const auto ping = router.invoke("core_ping", nlohmann::json::object());
    return ping.ok && ping.value.value("version", "") == YUKINAL_DESKTOP_VERSION ? 0 : 1;
  }
  UiServer ui_server;
  const auto url = resolve_ui_url(*options, ui_server);
  if (!url) return 2;

  std::unique_ptr<yukinal::desktop_host::DesktopDatabase> database;
  try {
    database = std::make_unique<yukinal::desktop_host::DesktopDatabase>(
        options->data_directory.value_or(yukinal::desktop_host::default_data_directory()));
  } catch (const std::exception&) {
    return 4;
  }

  try {
    const bool debug = options->dev_url.has_value();
    BridgeContext context(*database);
    std::vector<std::unique_ptr<BridgeContext>> auxiliary_windows;
    BridgeSessionCleanup cleanup(context, auxiliary_windows);
    auto window_events = context.lifetime;
    context.view = webview_create(debug ? 1 : 0, nullptr);
    if (context.view == nullptr) return 3;
#ifdef _WIN32
    set_yukinal_window_icon(context.view);
#endif
    context.initialize_replies();
    context.router.set_event_sink(
        [&context, &auxiliary_windows, window_events](const std::string& event, const nlohmann::json& payload) {
          std::lock_guard lock(window_events->mutex);
          if (!window_events->alive.load()) return;
          context.publish_event(event, payload);
          for (const auto& child : auxiliary_windows) child->publish_event(event, payload);
        });
#ifdef _WIN32
    const bool titlebar_overlay = yukinal::desktop_host::install_fused_frame(context.view);
    const std::string shell_bridge = std::string("window.__YUKINAL_HOST__.windowShell={titlebarOverlay:") +
        (titlebar_overlay ? "true" : "false") + ",updateContext:(context)=>"
        "window.__YUKINAL_HOST__.invoke('__shell.update_context',context).then(()=>undefined),"
        "updateSurface:(surface)=>window.__YUKINAL_HOST__.invoke('__shell.update_surface',surface),"
        "openWorkpage:(page)=>window.__YUKINAL_HOST__.invoke('__shell.open_workpage',page)};";
    context.open_workpage = [&](const nlohmann::json& page) -> yukinal::desktop_host::IpcReply {
      using yukinal::desktop_host::IpcReply;
      if (!context.active()) return {false, {{"code", "SHUTTING_DOWN"}, {"message", "The app is closing"}}};
      if (!page.is_object() || page.size() != 2 || !page.contains("kind") || !page["kind"].is_string() ||
          !page.contains("serverId") || !page["serverId"].is_string()) {
        return {false, {{"code", "INVALID_PARAMS"}, {"message", "A workpage requires a kind and server"}}};
      }
      const auto kind = page["kind"].get<std::string>();
      const auto server_id = page["serverId"].get<std::string>();
      if ((kind != "files" && kind != "terminal" && kind != "logs" && kind != "services") ||
          server_id.empty() || server_id.size() > 256 ||
          !std::regex_match(server_id, std::regex("[A-Za-z0-9_-]+"))) {
        return {false, {{"code", "INVALID_PARAMS"}, {"message", "This workpage cannot be detached"}}};
      }
      const auto servers = database->list_servers().at("servers");
      bool found = false;
      for (const auto& server : servers) if (server.at("id") == server_id) found = true;
      if (!found) return {false, {{"code", "NOT_FOUND"}, {"message", "Server no longer exists"}}};
      const auto key = kind + ":" + server_id;
      {
        std::lock_guard lock(window_events->mutex);
        for (const auto& child : auxiliary_windows) if (child->workpage_key == key) {
          const auto window = static_cast<HWND>(webview_get_window(child->view));
          ShowWindow(window, SW_RESTORE); SetForegroundWindow(window);
          return {true, {{"opened", true}}};
        }
        if (auxiliary_windows.size() >= 12) return {false, {{"code", "WINDOW_LIMIT"}, {"message", "Close the app to release inactive workpage windows"}}};
      }
      auto child = std::make_unique<BridgeContext>(context.shared_router, window_events, context.dispatcher);
      child->auxiliary = true; child->workpage_key = key;
      child->view = webview_create(debug ? 1 : 0, nullptr);
      if (!child->view) return {false, {{"code", "WINDOW_ERROR"}, {"message", "Could not create a workpage window"}}};
      set_yukinal_window_icon(child->view);
      child->initialize_replies();
      if (!context.active()) {
        destroy_bridge_window(*child);
        return {false, {{"code", "SHUTTING_DOWN"}, {"message", "The app is closing"}}};
      }
      webview_set_title(child->view, ("Yukinal · " + kind).c_str());
      webview_set_size(child->view, 480, 360, WEBVIEW_HINT_MIN);
      webview_set_size(child->view, 940, 640, WEBVIEW_HINT_NONE);
      if (webview_bind(child->view, "yukinalNativeInvoke", rpc_handler, child.get()) != WEBVIEW_ERROR_OK ||
          webview_init(child->view, kHostBridge) != WEBVIEW_ERROR_OK ||
          webview_init(child->view, "window.__YUKINAL_HOST__.workpageWindow={setPinned:(pinned)=>window.__YUKINAL_HOST__.invoke('__shell.pin',{pinned}),hide:()=>window.__YUKINAL_HOST__.invoke('__shell.hide',{})};") != WEBVIEW_ERROR_OK) {
        destroy_bridge_window(*child);
        return {false, {{"code", "WINDOW_ERROR"}, {"message", "Could not initialize the workpage bridge"}}};
      }
      if (!context.active()) {
        destroy_bridge_window(*child);
        return {false, {{"code", "SHUTTING_DOWN"}, {"message", "The app is closing"}}};
      }
      install_workpage_lifecycle(*child);
      const auto child_url = *url + (url->find('?') == std::string::npos ? "?" : "&") +
          "workpage=" + kind + "&server=" + server_id;
      if (webview_navigate(child->view, child_url.c_str()) != WEBVIEW_ERROR_OK) {
        uninstall_workpage_lifecycle(*child);
        destroy_bridge_window(*child);
        return {false, {{"code", "WINDOW_ERROR"}, {"message", "Could not load the workpage"}}};
      }
      { std::lock_guard lock(window_events->mutex); auxiliary_windows.push_back(std::move(child)); }
      if (const auto child_hwnd = static_cast<HWND>(webview_get_window(auxiliary_windows.back()->view))) {
        ShowWindow(child_hwnd, SW_SHOWNORMAL);
      }
      return {true, {{"opened", true}}};
    };
#endif
    if (webview_set_title(context.view, "Yukinal") != WEBVIEW_ERROR_OK ||
#ifdef _WIN32
        webview_set_size(context.view, 1100, 680, WEBVIEW_HINT_MIN) != WEBVIEW_ERROR_OK ||
#endif
        webview_set_size(context.view, 1440, 900, WEBVIEW_HINT_NONE) != WEBVIEW_ERROR_OK ||
        webview_bind(context.view, "yukinalNativeInvoke", rpc_handler, &context) !=
            WEBVIEW_ERROR_OK ||
        webview_init(context.view, kHostBridge) != WEBVIEW_ERROR_OK ||
#ifdef _WIN32
        webview_init(context.view, shell_bridge.c_str()) != WEBVIEW_ERROR_OK ||
#endif
        webview_navigate(context.view, url->c_str()) != WEBVIEW_ERROR_OK) {
      cleanup.close();
      return 3;
    }
    #ifdef _WIN32
    install_workpage_lifecycle(context);
    #endif
    // Warm the local Agent once per app session, without blocking the window.
    // Use the same serialized lane as explicit startup and subsequent queries.
    (void)context.dispatcher->submit("agent_spawn", nlohmann::json::object(), {});
    context.schedule_clock = std::thread(
        [dispatcher = context.dispatcher, clock = context.schedule_clock_control] {
      auto pending = std::make_shared<std::atomic_bool>(false);
      std::unique_lock lock(clock->mutex);
      while (!clock->stop_requested.load()) {
        if (!pending->exchange(true)) {
          const auto result = dispatcher->submit("__watch_tick", nlohmann::json::object(),
              [pending](auto) { pending->store(false); });
          if (result != yukinal::desktop_host::IpcSubmitResult::accepted) pending->store(false);
        }
        clock->wake.wait_for(lock, std::chrono::seconds(1),
                             [&] { return clock->stop_requested.load(); });
      }
    });
#ifdef _WIN32
    // Windows applies STARTUPINFO.wShowWindow (often SW_HIDE when spawned via
    // pnpm/Node shims) to the first ShowWindow() call inside webview_create().
    // A second explicit ShowWindow() after sizing guarantees the window is shown.
    if (const auto window = static_cast<HWND>(webview_get_window(context.view))) {
      ShowWindow(window, SW_SHOWNORMAL);
      UpdateWindow(window);
      SetForegroundWindow(window);
    }
#endif
    const auto result = webview_run(context.view);
    cleanup.close();
    return result == WEBVIEW_ERROR_OK ? 0 : 3;
  } catch (const webview::exception&) {
    return 3;
  }
}

}  // namespace

#ifdef _WIN32
namespace {
std::string to_utf8(const wchar_t* value) {
  const int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1,
                                        nullptr, 0, nullptr, nullptr);
  if (length <= 1) return {};
  std::string converted(static_cast<size_t>(length), '\0');
  if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, converted.data(), length,
                          nullptr, nullptr) <= 0) {
    return {};
  }
  converted.pop_back();
  return converted;
}
}  // namespace

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
  (void)SetCurrentProcessExplicitAppUserModelID(L"Yukinal.Desktop");
  int count = 0;
  auto** wide_arguments = CommandLineToArgvW(GetCommandLineW(), &count);
  if (wide_arguments == nullptr) return 2;
  std::vector<std::string> arguments;
  arguments.reserve(static_cast<size_t>(count));
  for (int index = 0; index < count; ++index) arguments.push_back(to_utf8(wide_arguments[index]));
  LocalFree(wide_arguments);
  return run(arguments);
}
#else
int main(int argc, char** argv) {
#ifndef _WIN32
  // Sidecar pipes can close while the host is draining callbacks. Let write()
  // report EPIPE rather than letting the default SIGPIPE action kill the UI.
  std::signal(SIGPIPE, SIG_IGN);
#endif
  return run(std::vector<std::string>(argv, argv + argc));
}
#endif
