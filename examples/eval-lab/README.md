# Yukinal AIOps Live Fault-Injection Lab

This optional Docker Compose lab provides reproducible live operational incidents
(`502 Connection refused`, `504 Gateway Timeout`, `413 Request Entity Too Large`)
for live demonstrations and end-to-end agent testing alongside the offline
deterministic harness (`python -m yukinal_evals`).

## Quick Start

```bash
cd examples/eval-lab
docker compose up -d

# Inject a fault
./inject-faults.sh 502-refused
curl -i http://127.0.0.1:18080/

# Restore baseline
./inject-faults.sh recover
```
