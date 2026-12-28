import { lazy, Suspense, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import brandMarkUrl from "../assets/brand-mark.png";
import { TeamHeartbeat, recordTeamAttention } from "../features/agent-team/TeamActivity.js";
import { AgentPanel } from "../features/agent/AgentPanel.js";
import { useOnboardingStore } from "../features/onboarding/onboarding-store.js";
import { ServerList } from "../features/servers/ServerList.js";
import { ServerAuthChallengeModal } from "../features/servers/ServerAuthChallengeModal.js";
import { HostKeyGate } from "../features/servers/HostKeyGate.js";
import { Icon, type IconName } from "../components/Icon.js";
import { PRIMARY_NAV, SERVER_PAGES, useWorkspaceStore, type PrimaryNav, type ServerPage } from "../stores/workspace-store.js";
import { ErrorBoundary } from "./ErrorBoundary.js";
import { ServerInspectorHeader } from "./ServerInspectorHeader.js";
import { isPreviewFixture } from "../lib/preview-mode.js";
import { useServers } from "../lib/servers.js";
import { useThemeStore } from "../stores/theme-store.js";

const GettingStarted = lazy(async () => ({ default: (await import("../features/onboarding/GettingStarted.js")).GettingStarted }));
const RuntimeSettings = lazy(async () => ({ default: (await import("../features/settings/RuntimeSettings.js")).RuntimeSettings }));
const ServerOverview = lazy(async () => ({ default: (await import("../features/overview/ServerOverview.js")).ServerOverview }));
const TerminalPane = lazy(async () => ({ default: (await import("../features/terminal/TerminalPane.js")).TerminalPane }));
const RemoteFilesPane = lazy(async () => ({ default: (await import("../features/files/RemoteFilesPane.js")).RemoteFilesPane }));
const ActivityFeed = lazy(async () => ({ default: (await import("../features/activity/ActivityFeed.js")).ActivityFeed }));
const ServicesPane = lazy(async () => ({ default: (await import("../features/services/ServicesPane.js")).ServicesPane }));
const LogsPane = lazy(async () => ({ default: (await import("../features/logs/LogsPane.js")).LogsPane }));
const AgentTeamPane = lazy(async () => ({ default: (await import("../features/agent-team/AgentTeamPane.js")).AgentTeamPane }));
type PrimaryNavItem = Exclude<PrimaryNav, "servers">;
const PRIMARY_NAV_META: Record<PrimaryNavItem, { label: string; icon: IconName }> = {
  agents: { label: "运维", icon: "agent" }, settings: { label: "设置", icon: "settings" },
};
const SERVER_PAGE_META: Record<ServerPage, { label: string; icon: IconName }> = {
  overview: { label: "概览", icon: "board" },
  terminal: { label: "终端", icon: "terminal" },
  files: { label: "文件", icon: "folder" },
  logs: { label: "日志", icon: "logs" },
  services: { label: "服务", icon: "services" },
  activity: { label: "活动", icon: "activity" },
};
function PageLoadingFallback() { return <div className="compact-empty" role="status">正在加载页面…</div>; }

const COMPACT_LAYOUT_QUERY = "(max-width: 1180px)";

function clampSplitWidth(width: number): number {
  const maxWidth = Math.max(360, Math.floor(window.innerWidth - 580));
  return Math.round(Math.min(maxWidth, Math.max(320, width)));
}

export function AppShell() {
  const primary = useWorkspaceStore((state) => state.primary);
  const serverPage = useWorkspaceStore((state) => state.serverPage);
  const serverDetailOpen = useWorkspaceStore((state) => state.serverDetailOpen);
  const selectedServerId = useWorkspaceStore((state) => state.selectedServerId);
  const setPrimary = useWorkspaceStore((state) => state.setPrimary);
  const setServerPage = useWorkspaceStore((state) => state.setServerPage);
  const theme = useThemeStore((state) => state.theme);
  const toggleTheme = useThemeStore((state) => state.toggleTheme);
  const servers = useServers({ enabled: false });
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [compact, setCompact] = useState(() => window.matchMedia(COMPACT_LAYOUT_QUERY).matches);
  const [contextOpen, setContextOpen] = useState(false);
  const [guideOpen, setGuideOpen] = useState(() => !isPreviewFixture() && !useOnboardingStore.getState().dismissed);
  // Keep opened terminal sessions mounted across tab & server switches so PTY sessions survive.
  const [mountedTerminals, setMountedTerminals] = useState<string[]>([]);
  const [inspectorWidth, setInspectorWidth] = useState<number | null>(() => {
    try {
      const saved = Number(window.localStorage.getItem("yukinal.inspectorWidth"));
      if (Number.isFinite(saved) && saved >= 320 && saved <= 1200) return clampSplitWidth(saved);
    } catch { /* ignore */ }
    return null;
  });
  const [draggingSplit, setDraggingSplit] = useState(false);
  const dragCleanupRef = useRef<(() => void) | null>(null);
  useEffect(() => () => { dragCleanupRef.current?.(); }, []);
  const startInspectorResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (compact || event.button !== 0) return;
    event.preventDefault();
    dragCleanupRef.current?.();
    const handleEl = event.currentTarget;
    const pointerId = event.pointerId;
    try { handleEl.setPointerCapture(pointerId); } catch { /* ignore */ }
    const startX = event.clientX;
    // Measure whichever pane sits on the right side of the splitter (in native
    // shell it is `.workspace-inspector`; in browser preview it is `.ai-workspace-column`).
    const inspectorRect = inspectorRef.current?.getBoundingClientRect();
    const aiRect = aiWorkspaceRef.current?.getBoundingClientRect();
    const rightPaneRect =
      inspectorRect && aiRect && aiRect.left > inspectorRect.left ? aiRect : inspectorRect;
    const startWidth = rightPaneRect?.width ?? inspectorWidth ?? 400;
    let latestWidth = clampSplitWidth(startWidth);
    let rafId = 0;
    setDraggingSplit(true);
    document.documentElement.classList.add("is-resizing");
    const onMove = (moveEvent: globalThis.PointerEvent) => {
      latestWidth = clampSplitWidth(startWidth - (moveEvent.clientX - startX));
      if (!rafId) {
        rafId = requestAnimationFrame(() => {
          rafId = 0;
          setInspectorWidth(latestWidth);
        });
      }
    };
    const cleanup = () => {
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      try { if (handleEl.hasPointerCapture(pointerId)) handleEl.releasePointerCapture(pointerId); } catch { /* ignore */ }
      document.documentElement.classList.remove("is-resizing");
      setDraggingSplit(false);
      dragCleanupRef.current = null;
    };
    const onUp = () => {
      setInspectorWidth(latestWidth);
      try { window.localStorage.setItem("yukinal.inspectorWidth", String(latestWidth)); } catch { /* ignore */ }
      cleanup();
    };
    dragCleanupRef.current = cleanup;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };
  const onSplitKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (compact) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight" && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    const base = inspectorWidth ?? 400;
    const maxWidth = Math.max(360, Math.floor(window.innerWidth - 580));
    const step = event.shiftKey ? 48 : 20;
    const next = event.key === "ArrowLeft"
      ? clampSplitWidth(base + step)
      : event.key === "ArrowRight"
        ? clampSplitWidth(base - step)
        : event.key === "Home"
          ? 320
          : maxWidth;
    setInspectorWidth(next);
    try { window.localStorage.setItem("yukinal.inspectorWidth", String(next)); } catch { /* ignore */ }
  };
  const resetInspectorWidth = () => {
    setInspectorWidth(null);
    try { window.localStorage.removeItem("yukinal.inspectorWidth"); } catch { /* ignore */ }
  };
  const sidebarRef = useRef<HTMLElement>(null);
  const sidebarToggleRef = useRef<HTMLButtonElement>(null);
  const contextToggleRef = useRef<HTMLButtonElement>(null);
  const inspectorRef = useRef<HTMLElement>(null);
  const aiWorkspaceRef = useRef<HTMLDivElement>(null);
  const previousPrimary = useRef(primary);
  const closeGuide = () => { useOnboardingStore.getState().dismiss(); setGuideOpen(false); };
  const detail = primary === "servers" && serverDetailOpen;
  const workbenchOpen = primary === "agents" || (primary === "servers" && !serverDetailOpen);
  const primaryActive = (item: PrimaryNavItem) => item === "agents" ? workbenchOpen : primary === item;

  useEffect(() => {
    if (detail && !guideOpen && serverPage === "terminal" && selectedServerId) {
      setMountedTerminals((current) => current.includes(selectedServerId) ? current : [...current, selectedServerId]);
    }
  }, [detail, guideOpen, serverPage, selectedServerId]);

  // Drop mounted terminal hosts for servers that no longer exist so deleted servers
  // cannot leak PTY sessions or IPC listeners indefinitely.
  useEffect(() => {
    if (!servers.data) return;
    const liveIds = new Set(servers.data.map((server) => server.id));
    setMountedTerminals((current) => {
      const next = current.filter((id) => liveIds.has(id));
      return next.length === current.length ? current : next;
    });
  }, [servers.data]);

  useEffect(() => {
    if (previousPrimary.current !== primary && window.matchMedia(COMPACT_LAYOUT_QUERY).matches) setContextOpen(true);
    previousPrimary.current = primary;
  }, [primary]);

  // Only the compact navigation is modal. The AI workspace never traps Tab or Escape.
  useEffect(() => {
    if (!sidebarOpen) return;
    const sidebar = sidebarRef.current;
    if (!sidebar) return;
    const frame = requestAnimationFrame(() => sidebar.querySelector<HTMLElement>("button")?.focus());
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.target instanceof HTMLElement && event.target.closest("dialog[open]")) return;
      if (event.key === "Escape") { event.preventDefault(); setSidebarOpen(false); return; }
      if (event.key !== "Tab") return;
      const items = Array.from(sidebar.querySelectorAll<HTMLElement>("button:not([disabled]), input:not([disabled]), [href]"))
        .filter((item) => item.getClientRects().length > 0);
      const first = items[0], last = items.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { cancelAnimationFrame(frame); document.removeEventListener("keydown", onKey); sidebarToggleRef.current?.focus({ preventScroll: true }); };
  }, [sidebarOpen]);
  useEffect(() => {
    const layout = window.matchMedia(COMPACT_LAYOUT_QUERY), navigation = window.matchMedia("(max-width: 720px)");
    const resize = () => {
      setSidebarOpen(false);
      setCompact(layout.matches);
      setInspectorWidth((current) => current === null ? null : clampSplitWidth(current));
    };
    const closeNavigation = () => setSidebarOpen(false);
    layout.addEventListener("change", resize); navigation.addEventListener("change", closeNavigation);
    return () => { layout.removeEventListener("change", resize); navigation.removeEventListener("change", closeNavigation); };
  }, []);
  const openContext = () => { setContextOpen(true); requestAnimationFrame(() => inspectorRef.current?.focus({ preventScroll: true })); };
  const returnToAI = () => {
    setContextOpen(false); setSidebarOpen(false);
    requestAnimationFrame(() => {
      const input = aiWorkspaceRef.current?.querySelector<HTMLTextAreaElement>('.agent-conversation textarea');
      if (input && !input.disabled) input.focus({ preventScroll: true });
      else aiWorkspaceRef.current?.focus({ preventScroll: true });
    });
  };
  const navigate = (item: PrimaryNavItem) => {
    setPrimary(item); closeGuide(); setSidebarOpen(false);
    if (window.matchMedia(COMPACT_LAYOUT_QUERY).matches) openContext();
  };
  const navigateTab = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const next = event.key === "ArrowRight" ? (index + 1) % SERVER_PAGES.length : event.key === "ArrowLeft" ? (index + SERVER_PAGES.length - 1) % SERVER_PAGES.length : event.key === "Home" ? 0 : event.key === "End" ? SERVER_PAGES.length - 1 : null;
    if (next === null) return;
    event.preventDefault(); const page = SERVER_PAGES[next];
    if (page) { setServerPage(page); document.getElementById(`server-tab-${page}`)?.focus(); }
  };
  const fullBleedPage = detail && !guideOpen && (serverPage === "terminal" || serverPage === "files");
  const shellStyle: CSSProperties | undefined = !compact && inspectorWidth !== null
    ? ({
        "--workspace-inspector-width": `${inspectorWidth}px`,
        "--workspace-agent-width": `${inspectorWidth}px`,
      } as CSSProperties)
    : undefined;
  return (
    <div onClickCapture={recordTeamAttention} onFocusCapture={recordTeamAttention} style={shellStyle} className={`app-shell ai-first ${sidebarOpen ? "navigation-open" : ""} ${compact && contextOpen ? "context-open" : ""}`} data-primary={primary}>
      <aside className="workspace-sidebar" id="workspace-sidebar" ref={sidebarRef} aria-label="工作区导航">
        <div className="workspace-brand">
          <img src={brandMarkUrl} alt="" className="workspace-brand-logo" width={20} height={20} />
          <span>Yukinal</span>
          <button
            type="button"
            className="workspace-brand-theme"
            aria-label={theme === "dark" ? "切换到浅色磨砂主题" : "切换到深色磨砂主题"}
            title={theme === "dark" ? "切换到浅色磨砂主题" : "切换到深色磨砂主题"}
            onClick={toggleTheme}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
            </svg>
          </button>
          <button type="button" className="icon-button navigation-close" aria-label="关闭导航" onClick={() => setSidebarOpen(false)}><Icon name="close" /></button>
        </div>
        <nav className="workspace-navigation" aria-label="主导航">{PRIMARY_NAV.map((item) => <button type="button" key={item} data-attention={`nav:${item}`} className={`workspace-nav-item team-operation-target ${primaryActive(item) ? "is-active" : ""}`} aria-current={primaryActive(item) ? "page" : undefined} onClick={() => navigate(item)}><Icon name={PRIMARY_NAV_META[item].icon} size="md" /><span>{PRIMARY_NAV_META[item].label}</span></button>)}</nav>
        <ServerList embedded onClose={() => setSidebarOpen(false)} onSelect={() => {
          setSidebarOpen(false); closeGuide();
          if (window.matchMedia(COMPACT_LAYOUT_QUERY).matches) openContext();
        }} onOpenWorkpage={() => {
          setSidebarOpen(false); closeGuide();
          setServerPage("services");
          if (window.matchMedia(COMPACT_LAYOUT_QUERY).matches) openContext();
        }} />
      </aside>
      {sidebarOpen ? <button type="button" className="navigation-scrim" aria-label="关闭导航" onClick={() => setSidebarOpen(false)} /> : null}
      <div className="ai-workspace-column" ref={aiWorkspaceRef} tabIndex={-1}>
        <AgentPanel workspace onAttentionRequested={returnToAI}
          workspaceControls={<>
          <button type="button" ref={sidebarToggleRef} className="icon-button navigation-toggle" aria-label="打开导航" aria-controls="workspace-sidebar" aria-expanded={sidebarOpen} onClick={() => setSidebarOpen(true)}><Icon name="projects" /></button>
          <button type="button" ref={contextToggleRef} className="icon-button context-toggle" aria-label="打开主工作区" aria-controls="workspace-inspector" aria-expanded={contextOpen} onClick={openContext}><Icon name="activity" /></button>
        </>} />
      </div>
      <div
        className={`workspace-pane-resizer${draggingSplit ? " is-dragging" : ""}`}
        role="separator"
        aria-orientation="vertical"
        aria-label="拖动调整对话与运维面板宽度"
        aria-valuemin={320}
        aria-valuemax={Math.max(360, Math.floor(window.innerWidth - 580))}
        aria-valuenow={inspectorWidth ?? 400}
        tabIndex={compact ? -1 : 0}
        title="拖动或使用方向键调整宽度，双击重置"
        onPointerDown={startInspectorResize}
        onKeyDown={onSplitKeyDown}
        onDoubleClick={resetInspectorWidth}
      />
      <main className="workspace-main workspace-inspector" id="workspace-inspector" ref={inspectorRef} tabIndex={-1} aria-label="主工作区">
        {detail && !guideOpen ? <ServerInspectorHeader onBack={() => setPrimary("agents")} onClose={returnToAI} /> : <header className="workspace-header is-titleless">
          <div className="workspace-header-meta">
            <button type="button" className="icon-button context-close" aria-label="关闭主工作区" onClick={returnToAI}><Icon name="close" /></button>
          </div>
        </header>}
        {detail && !guideOpen ? <div className="server-tabs" role="tablist" aria-label="服务器视图">{SERVER_PAGES.map((page, index) => <button key={page} type="button" role="tab" data-attention={`view:${page}`} data-server-id={selectedServerId ?? undefined} id={`server-tab-${page}`} aria-controls="server-view" aria-selected={serverPage === page} tabIndex={serverPage === page ? 0 : -1} onKeyDown={(event) => navigateTab(event, index)} onClick={() => setServerPage(page)} className={`server-tab ${serverPage === page ? "server-tab-active" : ""}`}><Icon name={SERVER_PAGE_META[page].icon} size="sm" /><span>{SERVER_PAGE_META[page].label}</span></button>)}</div> : null}
        <div className={`workspace-content${fullBleedPage ? " is-full-bleed" : ""}`} id={detail ? "server-view" : undefined} role={detail && !guideOpen ? "tabpanel" : undefined} aria-labelledby={detail && !guideOpen ? `server-tab-${serverPage}` : undefined} tabIndex={0}>
          {guideOpen ? <ErrorBoundary scope="onboarding"><Suspense fallback={<PageLoadingFallback />}><GettingStarted onClose={closeGuide} /></Suspense></ErrorBoundary> : null}
          <div hidden={guideOpen} className="workspace-pages">
            {primary === "settings" && !guideOpen ? <ErrorBoundary scope="settings"><Suspense fallback={<PageLoadingFallback />}><RuntimeSettings /></Suspense></ErrorBoundary> : null}
            {primary === "agents" && !guideOpen ? <ErrorBoundary scope="agents"><Suspense fallback={<PageLoadingFallback />}><AgentTeamPane onUseAgent={returnToAI} /></Suspense></ErrorBoundary> : null}
            {(primary === "servers" && !detail) && !guideOpen ? <ErrorBoundary scope="activity"><Suspense fallback={<PageLoadingFallback />}><ActivityFeed /></Suspense></ErrorBoundary> : null}
            {detail && !guideOpen ? <>
              {serverPage === "overview" ? <HostKeyGate serverId={selectedServerId}><ErrorBoundary scope="overview"><Suspense fallback={<PageLoadingFallback />}><ServerOverview key={selectedServerId} active={!compact || contextOpen} /></Suspense></ErrorBoundary></HostKeyGate> : null}
              {serverPage === "files" ? <HostKeyGate serverId={selectedServerId}><ErrorBoundary scope="files"><Suspense fallback={<PageLoadingFallback />}><RemoteFilesPane key={selectedServerId} serverId={selectedServerId} /></Suspense></ErrorBoundary></HostKeyGate> : null}
              {serverPage === "logs" ? <HostKeyGate serverId={selectedServerId}><ErrorBoundary scope="logs"><Suspense fallback={<PageLoadingFallback />}><LogsPane key={selectedServerId} serverId={selectedServerId} active={!compact || contextOpen} /></Suspense></ErrorBoundary></HostKeyGate> : null}
              {serverPage === "services" ? <HostKeyGate serverId={selectedServerId}><ErrorBoundary scope="services"><Suspense fallback={<PageLoadingFallback />}><ServicesPane key={selectedServerId} serverId={selectedServerId} active={!compact || contextOpen} /></Suspense></ErrorBoundary></HostKeyGate> : null}
              {serverPage === "activity" ? <ErrorBoundary scope="activity"><Suspense fallback={<PageLoadingFallback />}><ActivityFeed serverId={selectedServerId} /></Suspense></ErrorBoundary> : null}
            </> : null}
            {mountedTerminals.map((serverId) => {
              const terminalActive = detail && !guideOpen && serverPage === "terminal" && selectedServerId === serverId && (!compact || contextOpen);
              return <div key={`term-${serverId}`} className="workspace-terminal-host" hidden={!terminalActive}>
                <HostKeyGate serverId={serverId}><ErrorBoundary scope="terminal"><Suspense fallback={<PageLoadingFallback />}><TerminalPane serverId={serverId} active={terminalActive} /></Suspense></ErrorBoundary></HostKeyGate>
              </div>;
            })}
          </div>
        </div>
      </main>
      <TeamHeartbeat />
      <ServerAuthChallengeModal />
    </div>
  );
}
