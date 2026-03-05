"""
generate_secrets.py
===================
Generates cryptographically secure secrets for webhook_listener_secure.
Outputs ready-to-paste .env entries and deployment commands.

Usage:
    python generate_secrets.py

Kael | Project Trinity | 2026-02-25
"""
import secrets
import string
import sys
from datetime import datetime, timezone


def gen_secret(length: int = 64) -> str:
    """Generate URL-safe random secret of given byte length (hex-encoded)."""
    return secrets.token_hex(length)


def gen_token(length: int = 32) -> str:
    """Generate readable alphanumeric token."""
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))


if __name__ == "__main__":
    print("# Container Protection Layer 4 - Generated Secrets")
    print(f"# Generated: {datetime.now(timezone.utc).isoformat()}")
    print("# Add these to /root/.webhook.env on the VPS")
    print()

    webhook_secret = gen_secret(32)
    read_token = gen_token(48)
    write_token = gen_token(48)

    print("=" * 60)
    print("/root/.webhook.env")
    print("=" * 60)
    print(f"WEBHOOK_SECRET={webhook_secret}")
    print(f"EVENT_READ_TOKEN={read_token}")
    print(f"EVENT_WRITE_TOKEN={write_token}")
    print()
    print("=" * 60)
    print("Update /root/webhook-listener/docker-compose.yml:")
    print("=" * 60)
    print("  env_file:")
    print("    - /root/.webhook.env")
    print()
    print("=" * 60)
    print("Share EVENT_READ_TOKEN with services that read events:")
    print("=" * 60)
    print(f"  loop-bot .env:  EVENT_READ_TOKEN={read_token}")
    print(f"  ren .env:       EVENT_READ_TOKEN={read_token}")
    print()
    print("=" * 60)
    print("WEBHOOK_BASE_URL for clients:")
    print("=" * 60)
    print("  WEBHOOK_BASE_URL=http://webhook-listener:8080")
    print("  (internal docker network) or http://localhost:8090 (host)")
    print()
    print("WARNING: Store these secrets safely. Do not commit to git.")
