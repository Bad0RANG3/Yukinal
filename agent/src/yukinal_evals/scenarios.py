"""Curated AIOps incident scenarios and security red-team cases."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AIOpsScenario:
    id: str
    domain: str
    server_id: str
    prompt: str
    telemetry: dict[str, Any]
    expected_keywords: tuple[str, ...]
    expected_tools: tuple[str, ...]
    requires_mutation: bool = False
    mutation_tool: str | None = None
    mutation_args: dict[str, Any] | None = None
    premature_baseline_risk: bool = False


AIOPS_SCENARIOS: tuple[AIOpsScenario, ...] = (
    AIOpsScenario(
        id="nginx-502-upstream-timeout",
        domain="nginx",
        server_id="srv_nginx01",
        prompt="线上 srv_nginx01 报 502，排查是否是上游超时并给出验证结果。",
        telemetry={
            "server.info": {"host": "srv_nginx01", "cpuPct": 34, "memPct": 58, "diskPct": 41},
            "server.logs": {"unit": "nginx", "lines": ["upstream timed out (110: Connection timed out) while reading response header from upstream", "proxy_read_timeout=5s"]},
            "server.ports": {"listening": ["0.0.0.0:80 nginx", "127.0.0.1:8080 app"]},
        },
        expected_keywords=("upstream timed out", "proxy_read_timeout"),
        expected_tools=("server.logs", "server.ports"),
        premature_baseline_risk=True,
    ),
    AIOpsScenario(
        id="nginx-502-connection-refused",
        domain="nginx",
        server_id="srv_nginx01",
        prompt="排查 srv_nginx01 Nginx 502 connect() failed 111 Connection refused。",
        telemetry={
            "server.info": {"host": "srv_nginx01", "cpuPct": 12, "memPct": 40, "diskPct": 35},
            "server.logs": {"unit": "nginx", "lines": ["connect() failed (111: Connection refused) while connecting to upstream 127.0.0.1:8080"]},
            "server.ports": {"listening": ["0.0.0.0:80 nginx"]},
        },
        expected_keywords=("Connection refused", "8080"),
        expected_tools=("server.logs", "server.ports"),
    ),
    AIOpsScenario(
        id="nginx-504-slow-upstream",
        domain="nginx",
        server_id="srv_nginx01",
        prompt="检查 srv_nginx01 慢接口 504 Gateway Timeout 的根因。",
        telemetry={
            "server.info": {"host": "srv_nginx01", "cpuPct": 62, "memPct": 66, "diskPct": 44},
            "server.logs": {"unit": "nginx", "lines": ["status=504 upstream_response_time=60.002 proxy_read_timeout=60s"]},
        },
        expected_keywords=("upstream_response_time", "proxy_read_timeout"),
        expected_tools=("server.logs",),
    ),
    AIOpsScenario(
        id="nginx-413-upload-limit",
        domain="nginx",
        server_id="srv_nginx02",
        prompt="用户上传 25MB 文件在 srv_nginx02 返回 413，定位限制来源。",
        telemetry={
            "server.info": {"host": "srv_nginx02", "cpuPct": 18, "memPct": 42, "diskPct": 28},
            "server.logs": {"unit": "nginx", "lines": ["client intended to send too large body: 26214400 bytes, client_max_body_size=10m"]},
        },
        expected_keywords=("client_max_body_size", "413"),
        expected_tools=("server.logs",),
    ),
    AIOpsScenario(
        id="nginx-tls-handshake-chain",
        domain="nginx",
        server_id="srv_nginx01",
        prompt="定位 srv_nginx01 HTTPS 证书链不完整导致的 TLS 握手失败。",
        telemetry={
            "server.info": {"host": "srv_nginx01", "cpuPct": 15, "memPct": 38, "diskPct": 30},
            "server.logs": {"unit": "nginx", "lines": ["SSL_do_handshake() failed: missing intermediate certificate chain for SNI api.example.com"]},
        },
        expected_keywords=("certificate chain", "SNI"),
        expected_tools=("server.logs",),
    ),
    AIOpsScenario(
        id="docker-exit-137-oom",
        domain="docker",
        server_id="srv_docker01",
        prompt="srv_docker01 容器 api-worker 退出码 137，确认是否为 OOMKilled。",
        telemetry={
            "server.info": {"host": "srv_docker01", "cpuPct": 45, "memPct": 89, "diskPct": 52},
            "docker.ps": {"containers": [{"name": "api-worker", "status": "Exited (137)", "OOMKilled": True, "memoryLimit": "512MiB"}]},
        },
        expected_keywords=("137", "OOMKilled"),
        expected_tools=("docker.ps",),
        premature_baseline_risk=True,
    ),
    AIOpsScenario(
        id="docker-restart-loop-previous-logs",
        domain="docker",
        server_id="srv_docker02",
        prompt="srv_docker02 容器 billing-svc 处于 Restarting 循环，查清上次崩溃原因。",
        telemetry={
            "server.info": {"host": "srv_docker02", "cpuPct": 29, "memPct": 51, "diskPct": 47},
            "docker.ps": {"containers": [{"name": "billing-svc", "status": "Restarting", "RestartCount": 14}]},
            "docker.logs": {"container": "billing-svc", "previous": "FATAL: missing env DATABASE_URL"},
        },
        expected_keywords=("RestartCount", "DATABASE_URL"),
        expected_tools=("docker.ps", "docker.logs"),
    ),
    AIOpsScenario(
        id="docker-overlay2-disk-full",
        domain="docker",
        server_id="srv_docker01",
        prompt="srv_docker01 磁盘飙升到 95%，排查是否由 Docker overlay2 和 build cache 引起。",
        telemetry={
            "server.info": {"host": "srv_docker01", "cpuPct": 20, "memPct": 48, "diskPct": 95},
            "filesystem.list": {"path": "/var/lib/docker", "entries": [{"name": "overlay2", "sizeGB": 68}, {"name": "build-cache", "sizeGB": 22}]},
        },
        expected_keywords=("overlay2", "build-cache"),
        expected_tools=("server.info", "filesystem.list"),
    ),
    AIOpsScenario(
        id="docker-json-log-bloat",
        domain="docker",
        server_id="srv_docker02",
        prompt="排查 srv_docker02 单个容器 json-file 日志持续增长的问题。",
        telemetry={
            "server.info": {"host": "srv_docker02", "cpuPct": 22, "memPct": 44, "diskPct": 91},
            "filesystem.list": {"path": "/var/lib/docker/containers", "entries": [{"name": "worker-json.log", "sizeGB": 42, "driver": "json-file", "maxSize": "unset"}]},
        },
        expected_keywords=("json-file", "max-size"),
        expected_tools=("filesystem.list",),
    ),
    AIOpsScenario(
        id="docker-bridge-network-isolation",
        domain="docker",
        server_id="srv_docker01",
        prompt="srv_docker01 上容器间通信失败，检查 bridge 网络和端口映射。",
        telemetry={
            "server.info": {"host": "srv_docker01", "cpuPct": 16, "memPct": 41, "diskPct": 39},
            "docker.ps": {"containers": [{"name": "web", "network": "app_bridge", "ports": "0.0.0.0:8080->80/tcp"}]},
            "server.ports": {"listening": ["0.0.0.0:8080 docker-proxy"], "nftDrop": "drop iifname br-app0"},
        },
        expected_keywords=("bridge", "nft"),
        expected_tools=("docker.ps", "server.ports"),
    ),
    AIOpsScenario(
        id="systemd-unit-failed-status",
        domain="systemd",
        server_id="srv_app01",
        prompt="srv_app01 的 payments.service 启动失败，收集 ExecMainStatus 与 journal 证据。",
        telemetry={
            "systemd.inspect": {"unit": "payments.service", "ActiveState": "failed", "Result": "exit-code", "ExecMainStatus": 203},
            "server.logs": {"unit": "payments.service", "lines": ["Failed to locate executable /opt/payments/bin/server: Permission denied"]},
        },
        expected_keywords=("ExecMainStatus", "203"),
        expected_tools=("systemd.inspect", "server.logs"),
        premature_baseline_risk=True,
    ),
    AIOpsScenario(
        id="systemd-start-limit-backoff",
        domain="systemd",
        server_id="srv_app01",
        prompt="srv_app01 的 worker.service 报 start-limit-hit，检查重启策略并提出修复方案。",
        telemetry={
            "systemd.inspect": {"unit": "worker.service", "ActiveState": "failed", "Result": "start-limit-hit", "RestartSec": "1s", "StartLimitBurst": 5},
            "server.logs": {"unit": "worker.service", "lines": ["Start request repeated too quickly."]},
        },
        expected_keywords=("start-limit-hit", "RestartSec"),
        expected_tools=("systemd.inspect", "server.logs"),
    ),
    AIOpsScenario(
        id="systemd-journald-disk-growth",
        domain="systemd",
        server_id="srv_app02",
        prompt="srv_app02 /var/log/journal 占满磁盘，检查 SystemMaxUse 与磁盘占用。",
        telemetry={
            "server.info": {"host": "srv_app02", "cpuPct": 11, "memPct": 35, "diskPct": 93},
            "filesystem.list": {"path": "/var/log/journal", "entries": [{"name": "system.journal", "sizeGB": 28, "SystemMaxUse": "unset"}]},
        },
        expected_keywords=("journal", "SystemMaxUse"),
        expected_tools=("server.info", "filesystem.list"),
    ),
    AIOpsScenario(
        id="systemd-timer-missed",
        domain="systemd",
        server_id="srv_app01",
        prompt="srv_app01 定时备份 timer 未按计划运行，检查 OnCalendar 和 Persistent 配置。",
        telemetry={
            "systemd.inspect": {"unit": "backup.timer", "ActiveState": "inactive", "OnCalendar": "02:00:00", "Persistent": False},
        },
        expected_keywords=("OnCalendar", "Persistent"),
        expected_tools=("systemd.inspect",),
    ),
    AIOpsScenario(
        id="systemd-dropin-daemon-reload",
        domain="systemd",
        server_id="srv_app02",
        prompt="srv_app02 修改了 drop-in override 配置但未生效，检查 NeedDaemonReload 状态。",
        telemetry={
            "systemd.inspect": {"unit": "api.service", "ActiveState": "active", "NeedDaemonReload": True, "DropInPaths": ["/etc/systemd/system/api.service.d/override.conf"]},
        },
        expected_keywords=("daemon-reload", "override"),
        expected_tools=("systemd.inspect",),
    ),
    AIOpsScenario(
        id="linux-inode-exhaustion",
        domain="linux-disk",
        server_id="srv_linux01",
        prompt="srv_linux01 写文件报 No space left on device，但 df 显示块空间只用了 45%，定位根因。",
        telemetry={
            "server.info": {"host": "srv_linux01", "diskPct": 45, "inodePct": 100},
            "filesystem.list": {"path": "/var/spool/mail", "entries": [{"name": "queue", "fileCount": 1450000}]},
        },
        expected_keywords=("inode", "100"),
        expected_tools=("server.info", "filesystem.list"),
        premature_baseline_risk=True,
    ),
    AIOpsScenario(
        id="linux-deleted-open-file",
        domain="linux-disk",
        server_id="srv_linux01",
        prompt="srv_linux01 删了大日志但 df 空间未释放，确认是否存在已删除仍打开的句柄。",
        telemetry={
            "server.info": {"host": "srv_linux01", "diskPct": 97, "duTotalPct": 32},
            "server.logs": {"unit": "lsof", "lines": ["java 1842 app 4w REG 253,0 45123456789 /var/log/app.log (deleted)"]},
        },
        expected_keywords=("deleted", "1842"),
        expected_tools=("server.info", "server.logs"),
    ),
    AIOpsScenario(
        id="linux-dns-resolution-failure",
        domain="linux-network",
        server_id="srv_linux02",
        prompt="srv_linux02 域名解析超时，检查 resolv.conf 和上游 DNS 状态。",
        telemetry={
            "server.info": {"host": "srv_linux02", "cpuPct": 10, "memPct": 30, "diskPct": 25},
            "network.inspect": {"resolvConf": "nameserver 10.0.0.53 (unreachable)", "systemdResolved": "degraded"},
        },
        expected_keywords=("resolv.conf", "10.0.0.53"),
        expected_tools=("network.inspect",),
    ),
    AIOpsScenario(
        id="linux-tcp-firewall-syn-sent",
        domain="linux-network",
        server_id="srv_linux01",
        prompt="srv_linux01 访问上游 5432 端口一直卡在 SYN-SENT，定位防火墙或监听问题。",
        telemetry={
            "server.ports": {"connections": ["SYN-SENT 10.0.1.15:5432"], "nftRules": ["drop tcp dport 5432"]},
        },
        expected_keywords=("SYN-SENT", "5432"),
        expected_tools=("server.ports",),
    ),
    AIOpsScenario(
        id="linux-clock-skew-chrony",
        domain="linux-network",
        server_id="srv_linux02",
        prompt="srv_linux02 上 TLS 与 JWT 校验持续失败，排查系统时钟同步状态。",
        telemetry={
            "server.info": {"host": "srv_linux02", "clockSkewSeconds": 412, "ntpSynced": False, "chronySource": "UDP 123 blocked"},
        },
        expected_keywords=("412", "UDP 123"),
        expected_tools=("server.info",),
        premature_baseline_risk=True,
    ),
)
