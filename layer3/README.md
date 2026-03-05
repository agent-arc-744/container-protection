# Container Protection Layer 3 — Runtime Hardening
## Kael | Project Trinity | 2026-02-25

Layer 3 reduces the blast radius of any single compromised container or service
by enforcing least-privilege execution at the OS and container runtime level.

---

## What This Does

### Docker Containers
- Drops ALL Linux capabilities (`cap_drop: ALL`)
- Adds back only `NET_BIND_SERVICE` where needed
- Enforces `no-new-privileges` security option
- Applies custom seccomp profile (web services only)
- Sets memory, CPU, and PID limits
- Runs as non-root user

### Systemd Services (coda, ren, echo, echo-bridge, echo-relay)
- Creates dedicated `trinity-agent` system user (no shell, no login)
- `ProtectSystem=strict` — OS filesystem read-only
- `PrivateTmp=yes` — isolated /tmp per service
- `CapabilityBoundingSet=` — no capabilities
- `SystemCallFilter=@system-service` — allowlist syscalls
- Per-service `ReadWritePaths` for only what each service needs
- Memory and CPU quotas

---

## Applying Docker Hardening

```bash
# Apply to webhook-listener
cd /root/webhook-listener
docker compose -f docker-compose.yml     -f /root/kael_work/container-protection/layer3/docker-compose.security.yml     up -d

# Apply to ren-hub
cd /root/ren-hub
docker compose -f docker-compose.yml     -f /root/kael_work/container-protection/layer3/docker-compose.security.yml     up -d

# Apply to loop-bot
cd /root/loop-bot
docker compose -f docker-compose.yml     -f /root/kael_work/container-protection/layer3/docker-compose.security.yml     up -d
```

## Applying Systemd Hardening

```bash
# Create dedicated service user
useradd -r -s /sbin/nologin -M trinity-agent

# Install drop-in configs
for svc in coda ren echo echo-bridge echo-relay; do
    mkdir -p /etc/systemd/system/${svc}.service.d
    cp /root/kael_work/container-protection/layer3/systemd/${svc}.service.d/hardening.conf        /etc/systemd/system/${svc}.service.d/hardening.conf
done

# Grant trinity-agent access to required env files
chown trinity-agent:trinity-agent /root/.coda.env /root/.ren.env /root/.echo.env
chmod 640 /root/.coda.env /root/.ren.env /root/.echo.env

# Reload and restart
systemctl daemon-reload
for svc in coda ren echo echo-bridge echo-relay; do
    systemctl restart $svc
    systemctl status $svc --no-pager
done
```

## Verification

```bash
# Verify container capabilities
docker inspect webhook-listener --format '{{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}'

# Verify container user
docker exec webhook-listener id

# Verify systemd service user
systemctl show coda.service -p User
```
