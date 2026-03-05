# Threat Model — Project Trinity VPS
## Assessed by Kael | 2026-02-25

---

## Infrastructure Inventory

| Component | Type | Exposure |
|-----------|------|----------|
| webhook-listener | Docker container | 0.0.0.0:8090 (public internet) |
| ren-hub | Docker container | 127.0.0.1:8080 (localhost only) |
| loop-bot | Docker container | No exposed ports |
| coda.service | systemd | No exposed ports |
| ren.service | systemd | No exposed ports |
| echo.service | systemd | No exposed ports |
| echo-bridge.service | systemd | No exposed ports |
| echo-relay.service | systemd | No exposed ports |

---

## Findings

### CRITICAL

#### C-01: Plaintext credentials in ren-hub docker-compose.yml
- **File**: `/root/ren-hub/docker-compose.yml`
- **Exposed**: `OPTICALART_USER` and `OPTICALART_PASS` in plain text
- **Risk**: Anyone with VPS read access or git history access sees live credentials
- **Fix**: Move to `/root/.ren-hub.env`, reference via `env_file:` directive
- **Status**: Fixed by `fixes/fix_ren_hub_credentials.sh`

### HIGH

#### H-01: Unauthenticated webhook endpoint on public internet
- **Endpoint**: `POST http://68.183.75.152:8090/webhook`
- **Risk**: Any actor on the internet can inject arbitrary events into loop-bot data
- **Risk**: `GET /events` leaks all trading events publicly
- **Risk**: `DELETE /events` allows event queue wiping
- **Risk**: `POST /events/{id}/consume` allows marking events consumed
- **Fix**: HMAC-SHA256 request signing + Bearer token auth on read endpoints
- **Status**: Fixed by `layer4/webhook_listener_secure.py`

#### H-02: Volume mount exposes loop-bot trading data to webhook container
- **Mount**: `/root/loop-bot/data -> /data` in webhook-listener
- **Risk**: If webhook-listener is compromised, attacker has read/write to trading data
- **Fix**: Scope mount to read-only where possible, remove if not needed
- **Status**: Addressed in `layer3/docker-compose.security.yml`

#### H-03: All systemd agents running as root
- **Services**: coda, echo, echo-bridge, echo-relay, ren
- **Risk**: Compromise of any agent = full VPS root access
- **Fix**: Dedicated system users + systemd hardening
- **Status**: Fixed by `layer3/systemd/` drop-in configs

#### H-04: Containers running without security options
- **Containers**: ren-hub, webhook-listener (User="", CapDrop=[], SecurityOpt=[])
- **Risk**: Root inside container, full Linux capabilities, no seccomp
- **Fix**: cap_drop ALL, no-new-privileges, resource limits
- **Status**: Fixed by `layer3/docker-compose.security.yml`

### MEDIUM

#### M-01: No inter-service authentication
- Services communicate without any token or signature verification
- **Fix**: Shared HMAC secrets + Bearer tokens

#### M-02: No rate limiting on webhook endpoint
- Public endpoint has no request throttling
- **Fix**: slowapi rate limiter in Layer 4

#### M-03: No resource limits on containers
- Containers can consume unlimited CPU/memory
- **Fix**: mem_limit, cpus, pids_limit in Layer 3

---

## Layers

| Layer | Scope | Status |
|-------|-------|--------|
| 1 | Network isolation (separate bridge networks) | Existing |
| 2 | Secrets in .env files (partial) | Existing (with C-01 gap) |
| 3 | Runtime hardening (capabilities, seccomp, users, limits) | This PR |
| 4 | Zero-trust inter-service auth (HMAC, tokens, rate limiting) | This PR |
