import { useEffect, useRef, useState, type ReactNode } from "react";
import { APP_VERSION } from "@yukinal/shared";

import brandMarkUrl from "../assets/brand-mark.png";
import { isNativeDesktopShell, supportsNativeCaptionSurface, supportsNativeTitlebarControls, updateNativeCaptionSurface, updateNativeWindowContext } from "../lib/ipc.js";
import { useServers } from "../lib/servers.js";
import { useWorkspaceStore } from "../stores/workspace-store.js";
import { useThemeStore } from "../stores/theme-store.js";
import { readCaptionSurface } from "./caption-surface.js";

/** Native chrome reflects the same workspace state as the content it hosts. */
export function WindowFrame({ children }: { children: ReactNode }) {
  const native = isNativeDesktopShell();
  const captionSurface = native && supportsNativeCaptionSurface();
  const rootRef = useRef<HTMLDivElement>(null);
  const [captionJoined, setCaptionJoined] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const titlebarControls = supportsNativeTitlebarControls() && captionJoined;
  const section = useWorkspaceStore((state) => state.primary);
  const selectedServerId = useWorkspaceStore((state) => state.selectedServerId);
  const agentBusy = useWorkspaceStore((state) => state.agentBusy);
  // Observe the cache; AppShell owns fetching and polling.
  const servers = useServers({ enabled: false });
  const selected = section === "servers"
    ? servers.data?.find((server) => server.id === selectedServerId) : undefined;
  const serverName = selected?.name.replace(/[\u0000-\u001f\u007f]/gu, " ").slice(0, 160).replace(/\p{Surrogate}/gu, "�") ?? null;
  const serverStatus = selected?.status ?? null;

  useEffect(() => {
    if (!native) return;
    void updateNativeWindowContext({ section, serverName, serverStatus, agentBusy })
      .catch((error: unknown) => console.warn("Could not update native window context", error));
  }, [native, section, serverName, serverStatus, agentBusy]);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    let resizeIdleTimer = 0;
    const markResizing = () => {
      document.documentElement.classList.add("is-resizing");
      window.clearTimeout(resizeIdleTimer);
      resizeIdleTimer = window.setTimeout(() => {
        document.documentElement.classList.remove("is-resizing");
      }, 140);
    };
    window.addEventListener("resize", markResizing, { passive: true });
    if (!captionSurface) {
      return () => {
        window.removeEventListener("resize", markResizing);
        window.clearTimeout(resizeIdleTimer);
        document.documentElement.classList.remove("is-resizing");
      };
    }
    let frame = 0;
    let debounceTimer = 0;
    let previous = "";
    let revision = 0;
    let disposed = false;
    const commitSurface = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const surface = readCaptionSurface(root);
        // Height matters for maximize/restore, but repeated native layout
        // notifications with identical bounds must not restart the handshake.
        const serialized = JSON.stringify([surface, window.innerWidth, window.innerHeight]);
        if (serialized === previous) return;
        previous = serialized;
        const request = ++revision;
        // Only remove the HTML corners after native chrome confirms its cap.
        // A rejected bridge update must leave a complete, rounded panel visible.
        void updateNativeCaptionSurface(surface).then((presentation) => {
          if (disposed || request !== revision) return;
          setCaptionJoined(surface !== null);
          if (presentation) setMaximized(presentation.maximized);
        }).catch((error: unknown) => {
          if (disposed || request !== revision) return;
          previous = "";
          setCaptionJoined(false);
          console.warn("Could not update native caption surface", error);
        });
      });
    };
    const synchronize = () => {
      window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(commitSurface, 64);
    };
    const resize = new ResizeObserver(synchronize);
    resize.observe(root);
    const panel = root.querySelector(".agent-panel.agent-workspace");
    if (panel) resize.observe(panel);
    const mutation = new MutationObserver(synchronize);
    const shell = root.querySelector(".app-shell");
    if (shell) mutation.observe(shell, { attributes: true, attributeFilter: ["class", "style"] });
    window.addEventListener("resize", synchronize, { passive: true });
    // CSS-only HMR does not resize the panel; repaint the native cap too.
    import.meta.hot?.on("vite:afterUpdate", commitSurface);
    commitSurface();
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      window.clearTimeout(debounceTimer);
      window.clearTimeout(resizeIdleTimer);
      document.documentElement.classList.remove("is-resizing");
      resize.disconnect();
      mutation.disconnect();
      window.removeEventListener("resize", markResizing);
      window.removeEventListener("resize", synchronize);
      import.meta.hot?.off("vite:afterUpdate", commitSurface);
      void updateNativeCaptionSurface(null).catch(() => undefined);
    };
  }, [captionSurface]);

  const selectServer = useWorkspaceStore((state) => state.selectServer);
  const setPrimary = useWorkspaceStore((state) => state.setPrimary);
  const serverDetailOpen = useWorkspaceStore((state) => state.serverDetailOpen);
  const serverList = servers.data ?? [];
  const connectedCount = serverList.filter((server) => server.status === "connected").length;
  const activeServer = serverList.find((server) => server.id === selectedServerId);
  const contextTitle = serverDetailOpen && activeServer
    ? activeServer.name
    : section === "settings" ? "系统设置" : "运维工作台";
  const autoSelectedRef = useRef(false);
  const theme = useThemeStore((state) => state.theme);
  const toggleTheme = useThemeStore((state) => state.toggleTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = theme;
  }, [theme]);

  // In browser dev preview, land directly on the connected server that carries
  // the sample triage session (or the first connected server) so both the
  // dashboard and the AI column open populated and consistent.
  useEffect(() => {
    if (native || autoSelectedRef.current || selectedServerId || serverList.length === 0) return;
    const initial =
      serverList.find((server) => server.id === "srv_previewdb" && server.status === "connected") ??
      serverList.find((server) => server.status === "connected") ??
      serverList[0];
    if (initial) {
      autoSelectedRef.current = true;
      selectServer(initial.id);
    }
  }, [native, selectedServerId, serverList, selectServer]);

  useEffect(() => {
    if (native) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        document.querySelector<HTMLInputElement>(".server-search input")?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [native]);

  if (!native) {
    return (
      <div className="windows-fluent-shell">
        <header className="windows-fluent-titlebar" aria-label="窗口标题栏">
          <div className="windows-titlebar-left">
            <button type="button" className="windows-brand-badge" onClick={() => setPrimary("agents")} title="Yukinal">
              <img src={brandMarkUrl} alt="" className="windows-brand-logo" width={22} height={22} />
              <span className="windows-brand-title">Yukinal</span>
            </button>
            <span className="windows-titlebar-context" title={contextTitle}>{contextTitle}</span>
          </div>
          <div className="windows-titlebar-center">
            <button
              type="button"
              className="windows-search-capsule"
              onClick={() => document.querySelector<HTMLInputElement>(".server-search input")?.focus()}
              aria-label="搜索主机、IP 或环境 (Ctrl K)"
            >
              <svg className="search-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
              </svg>
              <span className="search-placeholder">搜索主机、IP 或环境…</span>
              <kbd className="search-shortcut">Ctrl K</kbd>
            </button>
          </div>
          <div className="windows-titlebar-right">
            <button
              type="button"
              className="windows-theme-toggle"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "切换到浅色磨砂主题" : "切换到深色磨砂主题"}
              title={theme === "dark" ? "切换到浅色磨砂主题" : "切换到深色磨砂主题"}
            >
              {theme === "dark" ? (
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
                </svg>
              ) : (
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
                </svg>
              )}
              <span>{theme === "dark" ? "浅色" : "深色"}</span>
            </button>
            <div
              className={`windows-status-pill${connectedCount > 0 ? " is-connected" : " is-idle"}`}
              title={`已连接 ${connectedCount} / ${serverList.length} 台服务器`}
            >
              <span className="status-dot" aria-hidden="true" />
              <span>{connectedCount > 0 ? `${connectedCount} 台主机在线` : "SSH 就绪"}</span>
            </div>
            <div className="windows-caption-buttons" aria-hidden="true">
              <span className="windows-caption-btn">
                <svg width="10" height="1" viewBox="0 0 10 1"><rect width="10" height="1" fill="currentColor"/></svg>
              </span>
              <span className="windows-caption-btn">
                <svg width="10" height="10" viewBox="0 0 10 10"><rect x="0.5" y="0.5" width="9" height="9" fill="none" stroke="currentColor" strokeWidth="1"/></svg>
              </span>
              <span className="windows-caption-btn is-close">
                <svg width="10" height="10" viewBox="0 0 10 10"><path d="M1 1 L9 9 M9 1 L1 9" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round"/></svg>
              </span>
            </div>
          </div>
        </header>
        <div className="windows-shell-body">
          {children}
        </div>
        <footer className="windows-fluent-statusbar">
          <div className="windows-statusbar-left">
            <span className="statusbar-connection">
              <span className={`statusbar-dot is-${activeServer?.status ?? "connected"}`} aria-hidden="true" />
              {activeServer
                ? `${activeServer.name} · ${activeServer.connection.username}@${activeServer.connection.host}:${activeServer.connection.port}`
                : `工作区就绪 · ${connectedCount}/${serverList.length} 台主机在线`}
            </span>
            <span className="sep">·</span>
            <span className="mono">SSH-2.0 / libssh2</span>
          </div>
          <div className="windows-statusbar-right">
            <span>{agentBusy ? "Agent 执行中" : "Agent 待命"}</span>
            <span className="sep">·</span>
            <span>Yukinal {APP_VERSION} · 桌面工作区</span>
          </div>
        </footer>
      </div>
    );
  }
  return <div ref={rootRef} role="group" aria-label={maximized ? "最大化工作区" : "工作区"}
    className={`native-workspace${captionJoined ? " native-caption-integrated" : ""}${titlebarControls ? " native-caption-controls" : ""}${maximized ? " native-window-maximized" : ""}`}
  >{children}</div>;
}
