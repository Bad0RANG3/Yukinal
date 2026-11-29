import { Icon } from "../components/Icon.js";
import { environmentLabel, SERVER_STATUS_LABEL } from "../lib/labels.js";
import { useServers } from "../lib/servers.js";
import { useWorkspaceStore } from "../stores/workspace-store.js";

/** Target identity stays visible while the center workspace scrolls. */
export function ServerInspectorHeader({ onClose }: { onBack?: () => void; onClose: () => void }) {
  const selectedServerId = useWorkspaceStore((state) => state.selectedServerId);
  const servers = useServers();
  const server = servers.data?.find((item) => item.id === selectedServerId);

  return (
    <header className="inspector-object-header" aria-label="当前服务器">
      {server ? <div className="inspector-object-identity">
        <div className="inspector-object-title-row">
          <h2>{server.name}</h2>
          <span className={`inspector-environment inspector-environment-${server.metadata.environment}`}>
            {environmentLabel(server.metadata.environment)}
          </span>
          {server.metadata.region ? <span className="inspector-region">{server.metadata.region}</span> : null}
          <span className={`inspector-connection inspector-connection-${server.status}`}>
            <span aria-hidden="true" />{SERVER_STATUS_LABEL[server.status]}
          </span>
          <button type="button" className="icon-button context-close" aria-label="关闭主工作区" onClick={onClose}><Icon name="close" /></button>
        </div>
        <p className="inspector-object-address"><code title={`${server.connection.username}@${server.connection.host}:${server.connection.port}`}>{server.connection.username}@{server.connection.host}:{server.connection.port}</code></p>
      </div> : null}
    </header>
  );
}
