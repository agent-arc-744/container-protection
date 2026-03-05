# Container Protection Layer 4 — Zero-Trust Inter-Service Auth
## Kael | Project Trinity | 2026-02-25

Layer 4 enforces authenticated communication between all services.
No service trusts another by default — every request must be signed or carry a valid token.

---

## What This Does

### webhook_listener_secure.py
Drop-in replacement for `webhook_listener.py` with:

| Endpoint | Auth Method | Rate Limit |
|----------|-------------|------------|
| GET /health | None (public) | — |
| POST /webhook | HMAC-SHA256 signature | 100/min/IP |
| GET /events | Bearer token (read) | 60/min/IP |
| POST /events/{id}/consume | Bearer token (read) | 60/min/IP |
| DELETE /events | Bearer token (write) | 60/min/IP |

### webhook_client.py
Python client library that handles signing automatically.

### HMAC Signing Protocol
```
Headers required on POST /webhook:
  X-Webhook-Timestamp: <unix timestamp>
  X-Webhook-Signature: <hmac-sha256(secret, timestamp + "." + body)>

Timestamp must be within 300 seconds of server time (replay prevention).
```

---

## Setup

### 1. Generate secrets
```bash
cd /root/kael_work/container-protection/layer4
python3 generate_secrets.py
```
Copy output to `/root/.webhook.env`.

### 2. Install secure webhook listener
```bash
# Install slowapi
docker exec webhook-listener pip install slowapi

# Replace webhook listener
cp layer4/webhook_listener_secure.py /root/webhook-listener/webhook_listener.py

# Add env_file to docker-compose.yml
# Add to services.webhook-listener:
#   env_file:
#     - /root/.webhook.env

# Rebuild and restart
cd /root/webhook-listener
docker compose up -d --build
```

### 3. Distribute tokens to clients
```bash
# Add to loop-bot .env:
EVENT_READ_TOKEN=<read-token>
WEBHOOK_SECRET=<webhook-secret>  # if loop-bot posts events
WEBHOOK_BASE_URL=http://webhook-listener:8080
```

### 4. Use webhook_client.py in agent code
```python
from webhook_client import WebhookClient

client = WebhookClient()  # reads env vars automatically

# Post event (auto-signed)
client.send_event("market", {"signal": "buy", "pair": "DGB/USDT"}, source="loop-bot")

# Read events
events = client.get_events(event_type="market", unconsumed_only=True)
for e in events:
    process(e)
    client.consume_event(e["id"])
```

## Verification

```bash
# Test unsigned request (should 401)
curl -X POST http://localhost:8090/webhook   -H "Content-Type: application/json"   -d '{"type":"market","data":{"test":true}}'

# Test unauthenticated /events (should 401)
curl http://localhost:8090/events

# Test health (should 200)
curl http://localhost:8090/health
```
