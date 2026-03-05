"""
webhook_listener_secure.py
==========================
Kryllax Webhook Listener - Layer 4 Hardened

Security features:
  - HMAC-SHA256 request signing (X-Webhook-Signature + X-Webhook-Timestamp)
  - Replay attack prevention (5 minute timestamp window)
  - Bearer token auth on read/management endpoints
  - Rate limiting (100 writes/min, 60 reads/min per IP)
  - Structured security logging

Env vars required:
  WEBHOOK_SECRET   - HMAC secret for POST /webhook signing
  EVENT_READ_TOKEN - Bearer token for GET /events, GET /events/*, POST /events/*/consume
  EVENT_WRITE_TOKEN - Bearer token for DELETE /events (privileged)

Kael | Project Trinity | 2026-02-25
"""
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from functools import wraps
from typing import Optional

from fastapi import FastAPI, Request, HTTPException, Depends, Header
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import uvicorn

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").encode()
EVENT_READ_TOKEN = os.environ.get("EVENT_READ_TOKEN", "")
EVENT_WRITE_TOKEN = os.environ.get("EVENT_WRITE_TOKEN", "")
EVENTS_FILE = "/data/webhook_events.json"
MAX_EVENTS = 500
TIMESTAMP_TOLERANCE_SECS = 300  # 5 minutes
VALID_TYPES = {"market", "bot", "system", "mission"}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
log = logging.getLogger("webhook")
sec_log = logging.getLogger("webhook.security")

# Startup validation
if not WEBHOOK_SECRET:
    log.warning("WEBHOOK_SECRET not set - POST /webhook is UNAUTHENTICATED")
if not EVENT_READ_TOKEN:
    log.warning("EVENT_READ_TOKEN not set - GET /events is UNAUTHENTICATED")
if not EVENT_WRITE_TOKEN:
    log.warning("EVENT_WRITE_TOKEN not set - DELETE /events is UNAUTHENTICATED")

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Kryllax Webhook Listener",
    version="2.0.0",
    docs_url=None,   # Disable swagger UI in production
    redoc_url=None,
)

# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

try:
    from slowapi import Limiter, _rate_limit_exceeded_handler
    from slowapi.util import get_remote_address
    from slowapi.errors import RateLimitExceeded
    limiter = Limiter(key_func=get_remote_address)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    RATE_LIMITING = True
    log.info("Rate limiting: enabled")
except ImportError:
    RATE_LIMITING = False
    log.warning("slowapi not installed - rate limiting disabled. Install: pip install slowapi")

    # Stub decorator when slowapi absent
    class _NoopLimiter:
        def limit(self, *a, **kw):
            def decorator(f):
                return f
            return decorator
    limiter = _NoopLimiter()

# ---------------------------------------------------------------------------
# Security helpers
# ---------------------------------------------------------------------------

def _client_ip(request: Request) -> str:
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def verify_hmac_signature(body: bytes, signature: str, timestamp: str) -> bool:
    """Verify HMAC-SHA256 signature and timestamp freshness."""
    if not WEBHOOK_SECRET:
        return True  # Auth not configured - allow (with warning logged at startup)

    # Validate timestamp freshness
    try:
        ts = int(timestamp)
    except (ValueError, TypeError):
        return False

    now = int(time.time())
    if abs(now - ts) > TIMESTAMP_TOLERANCE_SECS:
        return False

    # Compute expected signature: HMAC-SHA256(secret, timestamp + "." + body)
    message = f"{timestamp}.".encode() + body
    expected = hmac.new(WEBHOOK_SECRET, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_bearer_token(token: str, required: str) -> bool:
    """Constant-time bearer token comparison."""
    if not required:
        return True  # Auth not configured - allow (with warning)
    if not token:
        return False
    return hmac.compare_digest(token.encode(), required.encode())


async def require_read_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(HTTPBearer(auto_error=False))
) -> None:
    """FastAPI dependency: require EVENT_READ_TOKEN."""
    token = credentials.credentials if credentials else ""
    if not verify_bearer_token(token, EVENT_READ_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing read token")


async def require_write_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(HTTPBearer(auto_error=False))
) -> None:
    """FastAPI dependency: require EVENT_WRITE_TOKEN."""
    token = credentials.credentials if credentials else ""
    if not verify_bearer_token(token, EVENT_WRITE_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing write token")


# ---------------------------------------------------------------------------
# Event storage
# ---------------------------------------------------------------------------

def load_events():
    if not os.path.exists(EVENTS_FILE):
        return []
    try:
        with open(EVENTS_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return []


def save_events(events):
    os.makedirs(os.path.dirname(EVENTS_FILE), exist_ok=True)
    with open(EVENTS_FILE, "w") as f:
        json.dump(events, f, indent=2)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    """Public health endpoint."""
    return {
        "status": "ok",
        "service": "kryllax-webhook-listener",
        "version": "2.0.0",
        "time": datetime.now(timezone.utc).isoformat(),
        "auth": {
            "webhook_signing": bool(WEBHOOK_SECRET),
            "event_read_auth": bool(EVENT_READ_TOKEN),
            "event_write_auth": bool(EVENT_WRITE_TOKEN),
        }
    }


@app.post("/webhook")
@limiter.limit("100/minute")
async def receive_webhook(request: Request):
    """Receive signed webhook event."""
    ip = _client_ip(request)

    # Read raw body for HMAC verification
    body = await request.body()

    # Verify HMAC signature
    signature = request.headers.get("X-Webhook-Signature", "")
    timestamp = request.headers.get("X-Webhook-Timestamp", "")

    if WEBHOOK_SECRET and not verify_hmac_signature(body, signature, timestamp):
        sec_log.warning("REJECTED unsigned webhook from %s sig=%s ts=%s",
                        ip, signature[:16] if signature else "(none)", timestamp)
        raise HTTPException(status_code=401, detail="Invalid signature or stale timestamp")

    # Parse payload
    try:
        payload = json.loads(body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    event_type = payload.get("type", "system")
    if event_type not in VALID_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid event type. Use: {', '.join(sorted(VALID_TYPES))}"
        )

    event = {
        "id": str(int(time.time() * 1000)),
        "type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": payload.get("data", {}),
        "source": payload.get("source", "external"),
        "source_ip": ip,
        "consumed": False
    }

    events = load_events()
    events.append(event)
    if len(events) > MAX_EVENTS:
        events = events[-MAX_EVENTS:]
    save_events(events)

    log.info("[WEBHOOK] %s event from %s (%s)", event_type, event["source"], ip)
    return JSONResponse(status_code=200, content={"status": "received", "event_id": event["id"]})


@app.get("/events", dependencies=[Depends(require_read_token)])
@limiter.limit("60/minute")
def get_events(request: Request,
               event_type: str = None,
               unconsumed_only: bool = False,
               limit: int = 50):
    """List events (requires read token)."""
    events = load_events()
    if event_type:
        events = [e for e in events if e.get("type") == event_type]
    if unconsumed_only:
        events = [e for e in events if not e.get("consumed", False)]
    return {"events": events[-limit:], "total": len(events)}


@app.post("/events/{event_id}/consume", dependencies=[Depends(require_read_token)])
def consume_event(event_id: str):
    """Mark event consumed (requires read token)."""
    events = load_events()
    for event in events:
        if event.get("id") == event_id:
            event["consumed"] = True
            save_events(events)
            return {"status": "consumed", "event_id": event_id}
    raise HTTPException(status_code=404, detail="Event not found")


@app.delete("/events", dependencies=[Depends(require_write_token)])
def clear_consumed():
    """Clear consumed events (requires write token)."""
    events = load_events()
    before = len(events)
    events = [e for e in events if not e.get("consumed", False)]
    save_events(events)
    log.info("[EVENTS] Cleared %d consumed events, %d remaining", before - len(events), len(events))
    return {"cleared": before - len(events), "remaining": len(events)}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080, access_log=True)
