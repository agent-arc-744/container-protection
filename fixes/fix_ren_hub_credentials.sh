#!/usr/bin/env bash
# fix_ren_hub_credentials.sh
# ==========================
# Fixes C-01: Moves OPTICALART credentials from ren-hub docker-compose.yml
# into a dedicated .env file and rewrites the compose file to reference it.
#
# Kael | Project Trinity | 2026-02-25

set -euo pipefail

COMPOSE="/root/ren-hub/docker-compose.yml"
ENV_FILE="/root/.ren-hub.env"
BACKUP="/root/ren-hub/docker-compose.yml.bak.$(date +%Y%m%d_%H%M%S)"

echo "[fix_ren_hub_credentials] Starting credential migration..."

# --- Safety checks ---
if [ ! -f "$COMPOSE" ]; then
    echo "ERROR: $COMPOSE not found"
    exit 1
fi

if grep -q "OPTICALART_USER" "$COMPOSE"; then
    echo "[+] Found OPTICALART credentials in compose file - migrating..."
else
    echo "[=] OPTICALART credentials not found in compose file - already migrated or not present"
    exit 0
fi

# --- Extract credentials ---
USER_VAL=$(grep "OPTICALART_USER" "$COMPOSE" | sed 's/.*OPTICALART_USER=//; s/[[:space:]]*//')
PASS_VAL=$(grep "OPTICALART_PASS" "$COMPOSE" | sed 's/.*OPTICALART_PASS=//; s/[[:space:]]*//')

if [ -z "$USER_VAL" ] || [ -z "$PASS_VAL" ]; then
    echo "ERROR: Could not extract credential values from compose file"
    exit 1
fi

# --- Backup compose file ---
cp "$COMPOSE" "$BACKUP"
echo "[+] Backed up compose to: $BACKUP"

# --- Write env file ---
if [ -f "$ENV_FILE" ]; then
    echo "[!] $ENV_FILE already exists - appending missing keys only"
    grep -q "OPTICALART_USER" "$ENV_FILE" || echo "OPTICALART_USER=$USER_VAL" >> "$ENV_FILE"
    grep -q "OPTICALART_PASS" "$ENV_FILE" || echo "OPTICALART_PASS=$PASS_VAL" >> "$ENV_FILE"
else
    cat > "$ENV_FILE" << EOF
# ren-hub credentials
# Migrated from docker-compose.yml by fix_ren_hub_credentials.sh
# $(date -u +"%Y-%m-%dT%H:%M:%SZ")
OPTICALART_USER=$USER_VAL
OPTICALART_PASS=$PASS_VAL
EOF
    echo "[+] Created $ENV_FILE"
fi

# --- Secure env file ---
chmod 600 "$ENV_FILE"
echo "[+] Secured $ENV_FILE (chmod 600)"

# --- Rewrite docker-compose.yml ---
# Remove the environment block lines with OPTICALART and add env_file directive
python3 << PYEOF
import yaml, sys

with open("$COMPOSE", "r") as f:
    data = yaml.safe_load(f)

service = data.get("services", {}).get("ren-hub", {})

# Remove OPTICALART from environment
env = service.get("environment", [])
if isinstance(env, list):
    env = [e for e in env if not str(e).startswith(("OPTICALART_USER", "OPTICALART_PASS"))]
elif isinstance(env, dict):
    env.pop("OPTICALART_USER", None)
    env.pop("OPTICALART_PASS", None)
service["environment"] = env

# Add env_file directive
existing_env_files = service.get("env_file", [])
if isinstance(existing_env_files, str):
    existing_env_files = [existing_env_files]
if "$ENV_FILE" not in existing_env_files:
    existing_env_files.append("$ENV_FILE")
service["env_file"] = existing_env_files

data["services"]["ren-hub"] = service

with open("$COMPOSE", "w") as f:
    yaml.dump(data, f, default_flow_style=False, sort_keys=False)

print("[+] Rewrote docker-compose.yml - credentials removed from environment block")
PYEOF

echo ""
echo "[fix_ren_hub_credentials] Done."
echo ""
echo "Next steps:"
echo "  1. Verify: cat $ENV_FILE"
echo "  2. Verify: cat $COMPOSE (should NOT contain OPTICALART_PASS)"
echo "  3. Restart ren-hub: cd /root/ren-hub && docker compose up -d"
echo "  4. Verify health: curl http://localhost:8080/health"
echo ""
echo "IMPORTANT: If you have a git repo for ren-hub, audit history for leaked creds:"
echo "  git log --all --full-history -- docker-compose.yml"
echo "  Consider: git filter-repo or BFG Repo Cleaner to scrub history"
