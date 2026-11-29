import { lazy, Suspense, useEffect, useRef, useState, type KeyboardEvent } from "react";
import brandMarkUrl from "../assets/brand-mark.png";
import { TeamHeartbeat, recordTeamAttention } from "../features/agent-nist/TeamActivity.js";
import { AgentPanel } from "../features/agent/AgentPanel.js";
import { useOnboardingStore } from "../features/onboarding/onboarding-store.js";
import { ServerList } from "../features/servers/ServerList.js";
import { ServerAuthChallengeModal } from "../features/servers/ServerAuthChallengeModal.js";
import { HostKeyGate } from "../features/servers/HostKeyGate.js";
import { Icon, type IconName } from "../components/Icon.js";
import { PRIMARY_NAV, SERVER_PAGES, useWorkspaceStore, type PrimaryNav, type ServerPage } from "../stores/workspace-store.js";
import { ServerInspectorHeader } from "./ServerInspectorHeader.js";
import { isPreviewFixture } from "../lib/preview-fixtures.js";

const GettingStarted = lazy(async () => ({ default: (await import("../features/onboarding/GettingStarted.js")).GettingStarted }));
const RuntimeSettings = lazy(async () => ({ default: (await import("../features/settings/RuntimeSettings.js")).RuntimeSettings }));
const ServerOverview = lazy(async () => ({ default: (await import("../features/overview/ServerOverview.js")).ServerOverview }));
const TerminalPane = lazy(async () => ({ default: (await import("../features/terminal/TerminalPane.js")).TerminalPane }));
const RemoteFilesPane = lazy(async () => ({ default: (await import("../features/files/RemoteFilesPane.js")).RemoteFilesPane }));
const ActivityFeed = lazy(async () => ({ default: (await import("../features/activity/ActivityFeed.js")).ActivityFeed }));
const ServicesPane = lazy(async () => ({ default: (await import("../features/services/ServicesPane.js")).ServicesPane }));
const LogsPane = lazy(async () => ({ default: (await import("../features/logs/LogsPane.js")).LogsPane }));
const AgentNistPane = lazy(async () => ({ default: (await import("../features/agent-nist/AgentNistPane.js")).AgentNistPane }));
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

export function AppShell() {
  const primary = useWorkspaceStore((state) => state.primary);
  const serverPage = useWorkspaceStore((state) => state.serverPage);
  const serverDetailOpen = useWorkspaceStore((state) => state.serverDetailOpen);
  const selectedServerId = useWorkspaceStore((state) => state.selectedServerId);
  const setPrimary = useWorkspaceStore((state) => state.setPrimary);
  const setServerPage = useWorkspaceStore((state) => state.setServerPage);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [compact, setCompact] = useState(() => window.matchMedia("(max-width: 1023px)").matches);
  const [contextOpen, setContextOpen] = useState(false);
  const [guideOpen, setGuideOpen] = useState(() => !isPreviewFixture() && !useOnboardingStore.getState().dismissed);
  // Keep opened terminal sessions mounted across tab & server switches so PTY sessions survive.
  const [mountedTerminals, setMountedTerminals] = useState<string[]>([]);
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

  useEffect(() => {
    if (previousPrimary.current !== primary && window.matchMedia("(max-width: 1023px)").matches) setContextOpen(true);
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
    const layout = window.matchMedia("(max-width: 1023px)"), navigation = window.matchMedia("(max-width: 720px)");
    const resize = () => { setSidebarOpen(false); setCompact(layout.matches); };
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
    if (window.matchMedia("(max-width: 1023px)").matches) openContext();
  };
  const navigateTab = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const next = event.key === "ArrowRight" ? (index + 1) % SERVER_PAGES.length : event.key === "ArrowLeft" ? (index + SERVER_PAGES.length - 1) % SERVER_PAGES.length : event.key === "Home" ? 0 : event.key === "End" ? SERVER_PAGES.length - 1 : null;
    if (next === null) return;
    event.preventDefault(); const page = SERVER_PAGES[next];
    if (page) { setServerPage(page); document.getElementById(`server-tab-${page}`)?.focus(); }
  };
  const fullBleedPage = detail && !guideOpen && (serverPage === "terminal" || serverPage === "files");
  return (
    <div onClickCapture={recordTeamAttention} onFocusCapture={recordTeamAttention} className={`app-shell ai-first ${sidebarOpen ? "navigation-open" : ""} ${compact && contextOpen ? "context-open" : ""}`} data-primary={primary}>
      <aside className="workspace-sidebar" id="workspace-sidebar" ref={sidebarRef} aria-label="工作区导航">
        <div className="workspace-brand">
          <img src={brandMarkUrl} alt="" className="workspace-brand-logo" width={20} height={20} />
          <span>Yukinal</span>
          <button
            type="button"
            className="workspace-brand-theme"
            aria-label="切换浅色或深色主题"
            title="切换浅色 / 深色磨砂主题"
            onClick={() => {
              const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
              document.documentElement.setAttribute("data-theme", next);
              document.documentElement.style.colorScheme = next;
              try { window.localStorage.setItem("yukinal.theme", next); } catch { /* ignore */ }
            }}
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
          if (window.matchMedia("(max-width: 1023px)").matches) openContext();
        }} onOpenWorkpage={() => {
          setSidebarOpen(false); closeGuide();
          setServerPage("services");
          if (window.matchMedia("(max-width: 1023px)").matches) openContext();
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
      <main className="workspace-main workspace-inspector" id="workspace-inspector" ref={inspectorRef} tabIndex={-1} aria-label="主工作区">
        {detail && !guideOpen ? <ServerInspectorHeader onBack={() => setPrimary("agents")} onClose={returnToAI} /> : <header className="workspace-header is-titleless">
          <div className="workspace-header-meta">
            <button type="button" className="icon-button context-close" aria-label="关闭主工作区" onClick={returnToAI}><Icon name="close" /></button>
          </div>
        </header>}
        {detail && !guideOpen ? <div className="server-tabs" role="tablist" aria-label="服务器视图">{SERVER_PAGES.map((page, index) => <button key={page} type="button" role="tab" data-attention={`view:${page}`} data-server-id={selectedServerId ?? undefined} id={`server-tab-${page}`} aria-controls="server-view" aria-selected={serverPage === page} tabIndex={serverPage === page ? 0 : -1} onKeyDown={(event) => navigateTab(event, index)} onClick={() => setServerPage(page)} className={`server-tab ${serverPage === page ? "server-tab-active" : ""}`}><Icon name={SERVER_PAGE_META[page].icon} size="sm" /><span>{SERVER_PAGE_META[page].label}</span></button>)}</div> : null}
        <div className={`workspace-content${fullBleedPage ? " is-full-bleed" : ""}`} id={detail ? "server-view" : undefined} role={detail && !guideOpen ? "tabpanel" : undefined} aria-labelledby={detail && !guideOpen ? `server-tab-${serverPage}` : undefined} tabIndex={0}>
          {guideOpen ? <Suspense fallback={<PageLoadingFallback />}><GettingStarted onClose={closeGuide} /></Suspense> : null}
          <div hidden={guideOpen} className="workspace-pages">
            {primary === "settings" && !guideOpen ? <Suspense fallback={<PageLoadingFallback />}><RuntimeSettings /></Suspense> : null}
            {primary === "agents" && !guideOpen ? <Suspense fallback={<PageLoadingFallback />}><AgentNistPane onUseAgent={returnToAI} /></Suspense> : null}
            {(primary === "servers" && !detail) && !guideOpen ? <Suspense fallback={<PageLoadingFallback />}><ActivityFeed /></Suspense> : null}
            {detail && !guideOpen ? <>
              {serverPage === "overview" ? <HostKeyGate serverId={selectedServerId}><Suspense fallback={<PageLoadingFallback />}><ServerOverview key={selectedServerId} active={!compact || contextOpen} /></Suspense></HostKeyGate> : null}
              {serverPage === "files" ? <HostKeyGate serverId={selectedServerId}><Suspense fallback={<PageLoadingFallback />}><RemoteFilesPane key={selectedServerId} serverId={selectedServerId} /></Suspense></HostKeyGate> : null}
              {serverPage === "logs" ? <HostKeyGate serverId={selectedServerId}><Suspense fallback={<PageLoadingFallback />}><LogsPane key={selectedServerId} serverId={selectedServerId} active={!compact || contextOpen} /></Suspense></HostKeyGate> : null}
              {serverPage === "services" ? <HostKeyGate serverId={selectedServerId}><Suspense fallback={<PageLoadingFallback />}><ServicesPane key={selectedServerId} serverId={selectedServerId} active={!compact || contextOpen} /></Suspense></HostKeyGate> : null}
              {serverPage === "activity" ? <Suspense fallback={<PageLoadingFallback />}><ActivityFeed serverId={selectedServerId} /></Suspense> : null}
            </> : null}
            {mountedTerminals.map((serverId) => {
              const terminalActive = detail && !guideOpen && serverPage === "terminal" && selectedServerId === serverId && (!compact || contextOpen);
              return <div key={`term-${serverId}`} className="workspace-terminal-host" hidden={!terminalActive}>
                <HostKeyGate serverId={serverId}><Suspense fallback={<PageLoadingFallback />}><TerminalPane serverId={serverId} active={terminalActive} /></Suspense></HostKeyGate>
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
