#!/usr/bin/env bash
# deploy.sh
# =========
# Container Protection Layers 3 & 4 — Full Deployment
# Kael | Project Trinity | 2026-02-25
#
# Run as root on VPS 68.183.75.152
# Usage:
#   chmod +x deploy.sh
#   ./deploy.sh            # full deploy
#   ./deploy.sh --dry-run  # show what would happen
#   ./deploy.sh --layer3   # layer 3 only
#   ./deploy.sh --layer4   # layer 4 only
#   ./deploy.sh --fix-creds # credential fix only

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=false
LAYER3=true
LAYER4=true
FIX_CREDS=true
TRINITY_USER="trinity-agent"

# Parse args
for arg in "$@"; do
    case $arg in
        --dry-run)   DRY_RUN=true ;;
        --layer3)    LAYER4=false; FIX_CREDS=false ;;
        --layer4)    LAYER3=false; FIX_CREDS=false ;;
        --fix-creds) LAYER3=false; LAYER4=false ;;
    esac
done

GREEN="\033[0;32m"
YELLOW="\033[1;33m"
RED="\033[0;31m"
NC="\033[0m"

log()  { echo -e "${GREEN}[+]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
err()  { echo -e "${RED}[ERR]${NC} $*"; }
run()  {
    if [ "$DRY_RUN" = true ]; then
        echo -e "  ${YELLOW}[DRY]${NC} $*"
    else
        eval "$*"
    fi
}

echo ""
echo "====================================================="
echo " Container Protection Layers 3 & 4"
echo " Project Trinity | Kael | 2026-02-25"
echo "====================================================="
[ "$DRY_RUN" = true ] && warn "DRY RUN MODE — no changes will be made"
echo ""

# --------------------------------------------------------
# CRITICAL FIX: Credentials
# --------------------------------------------------------
if [ "$FIX_CREDS" = true ]; then
    log "Step 0: Fixing C-01 — OPTICALART credentials in ren-hub compose"
    run "bash $DIR/fixes/fix_ren_hub_credentials.sh"
    echo ""
fi

# --------------------------------------------------------
# LAYER 4: Zero-Trust Webhook Auth
# --------------------------------------------------------
if [ "$LAYER4" = true ]; then
    log "Step 1: Layer 4 — Installing secure webhook listener"

    # Check if .webhook.env exists, generate if not
    if [ ! -f /root/.webhook.env ]; then
        log "Generating webhook secrets..."
        run "python3 $DIR/layer4/generate_secrets.py > /tmp/webhook_secrets.txt"
        run "cat /tmp/webhook_secrets.txt"
        warn "Copy the .webhook.env block above and save to /root/.webhook.env, then re-run deploy.sh"
        warn "Exiting so you can save secrets first."
        exit 0
    fi

    log "Installing slowapi in webhook-listener container..."
    run "docker exec webhook-listener pip install slowapi --quiet 2>/dev/null || \
         docker exec -u root webhook-listener pip install slowapi --quiet"

    log "Deploying webhook_listener_secure.py..."
    run "cp $DIR/layer4/webhook_listener_secure.py /root/webhook-listener/webhook_listener.py"

    # Add env_file to webhook-listener docker-compose if not present
    if ! grep -q ".webhook.env" /root/webhook-listener/docker-compose.yml; then
        log "Adding env_file to webhook-listener docker-compose.yml..."
        run "python3 -c \"
import yaml
with open('/root/webhook-listener/docker-compose.yml') as f:
    data = yaml.safe_load(f)
svc = data['services']['webhook-listener']
env_files = svc.get('env_file', [])
if isinstance(env_files, str): env_files = [env_files]
if '/root/.webhook.env' not in env_files:
    env_files.append('/root/.webhook.env')
svc['env_file'] = env_files
data['services']['webhook-listener'] = svc
with open('/root/webhook-listener/docker-compose.yml', 'w') as f:
    yaml.dump(data, f, default_flow_style=False)
print('docker-compose.yml updated')
\""
    fi

    log "Rebuilding and restarting webhook-listener..."
    run "cd /root/webhook-listener && docker compose up -d --build"
    run "sleep 3"
    log "Verifying webhook health..."
    run "curl -sf http://localhost:8090/health | python3 -m json.tool"
    echo ""
fi

# --------------------------------------------------------
# LAYER 3: Runtime Hardening
# --------------------------------------------------------
if [ "$LAYER3" = true ]; then
    log "Step 2: Layer 3 — Creating trinity-agent system user"
    if id "$TRINITY_USER" &>/dev/null; then
        warn "User $TRINITY_USER already exists — skipping creation"
    else
        run "useradd -r -s /sbin/nologin -M -d /nonexistent $TRINITY_USER"
        log "Created system user: $TRINITY_USER"
    fi

    log "Step 3: Layer 3 — Installing systemd hardening drop-ins"
    for svc in coda ren echo echo-bridge echo-relay; do
        DROPIN_SRC="$DIR/layer3/systemd/${svc}.service.d/hardening.conf"
        DROPIN_DST="/etc/systemd/system/${svc}.service.d/hardening.conf"
        if [ -f "$DROPIN_SRC" ]; then
            run "mkdir -p /etc/systemd/system/${svc}.service.d"
            run "cp $DROPIN_SRC $DROPIN_DST"
            log "  Installed: $DROPIN_DST"
        else
            warn "  Missing drop-in for $svc — skipping"
        fi
    done

    log "Step 4: Layer 3 — Setting env file ownership for trinity-agent"
    for envf in /root/.coda.env /root/.ren.env /root/.echo.env /root/.emitter.env; do
        if [ -f "$envf" ]; then
            run "chown $TRINITY_USER:$TRINITY_USER $envf"
            run "chmod 640 $envf"
            log "  Secured: $envf"
        fi
    done

    log "Step 5: Layer 3 — Reloading systemd and restarting services"
    run "systemctl daemon-reload"
    for svc in coda ren echo echo-bridge echo-relay; do
        if systemctl is-active --quiet $svc 2>/dev/null; then
            run "systemctl restart $svc"
            run "sleep 1"
            if [ "$DRY_RUN" = false ]; then
                if systemctl is-active --quiet $svc; then
                    log "  $svc: restarted OK"
                else
                    err "  $svc: FAILED to restart — check: journalctl -u $svc -n 50"
                fi
            fi
        else
            warn "  $svc not running — skipping restart"
        fi
    done

    log "Step 6: Layer 3 — Applying Docker security overrides to running containers"
    warn "NOTE: Docker security overrides require container rebuild to take full effect"
    warn "Run manually when ready:"
    echo "  cd /root/webhook-listener && docker compose -f docker-compose.yml -f $DIR/layer3/docker-compose.security.yml up -d"
    echo "  cd /root/ren-hub         && docker compose -f docker-compose.yml -f $DIR/layer3/docker-compose.security.yml up -d"
    echo "  cd /root/loop-bot        && docker compose -f docker-compose.yml -f $DIR/layer3/docker-compose.security.yml up -d"
    echo ""
fi

# --------------------------------------------------------
# VERIFICATION
# --------------------------------------------------------
log "Verification"
echo ""
echo "--- Container status ---"
run "docker ps --format 'table {{.Names}}\t{{.Status}}'"
echo ""
echo "--- Service status ---"
for svc in coda ren echo echo-bridge echo-relay; do
    if [ "$DRY_RUN" = false ]; then
        STATUS=$(systemctl is-active $svc 2>/dev/null || echo "unknown")
        echo "  $svc: $STATUS"
    fi
done
echo ""
echo "--- Webhook auth status ---"
if [ "$DRY_RUN" = false ] && [ "$LAYER4" = true ]; then
    AUTH_STATUS=$(curl -sf http://localhost:8090/health 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('auth',{}))" 2>/dev/null || echo "webhook not reachable")
    echo "  $AUTH_STATUS"
fi
echo ""
echo "====================================================="
log "Container Protection Layers 3 & 4 deployed."
echo "  Threat model: $DIR/threat_model.md"
echo "  Layer 3 docs: $DIR/layer3/README.md"
echo "  Layer 4 docs: $DIR/layer4/README.md"
echo "====================================================="
