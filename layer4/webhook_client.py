"""
webhook_client.py
=================
Signing client for posting authenticated events to webhook_listener_secure.

Usage:
    from webhook_client import WebhookClient

    client = WebhookClient(
        base_url="http://localhost:8090",
        webhook_secret="your-secret",
        read_token="your-read-token",
        write_token="your-write-token",
    )

    # Post a signed event
    result = client.send_event(
        event_type="market",
        data={"signal": "buy", "pair": "DGB/USDT"},
        source="loop-bot",
    )

    # Read events
    events = client.get_events(event_type="market", unconsumed_only=True)

Kael | Project Trinity | 2026-02-25
"""
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, List, Optional

try:
    import requests
except ImportError:
    raise ImportError("requests not installed. Run: pip install requests")


class WebhookClientError(Exception):
    pass


class WebhookClient:
    """Authenticated client for the Kryllax webhook listener."""

    def __init__(
        self,
        base_url: str = None,
        webhook_secret: str = None,
        read_token: str = None,
        write_token: str = None,
        timeout: int = 10,
    ):
        """
        Args:
            base_url: Webhook listener URL (default: WEBHOOK_BASE_URL env var)
            webhook_secret: HMAC secret for signing POSTs (default: WEBHOOK_SECRET env var)
            read_token: Bearer token for GET /events (default: EVENT_READ_TOKEN env var)
            write_token: Bearer token for DELETE /events (default: EVENT_WRITE_TOKEN env var)
            timeout: Request timeout in seconds
        """
        self.base_url = (base_url or os.environ.get("WEBHOOK_BASE_URL", "http://localhost:8090")).rstrip("/")
        self._webhook_secret = (webhook_secret or os.environ.get("WEBHOOK_SECRET", "")).encode()
        self._read_token = read_token or os.environ.get("EVENT_READ_TOKEN", "")
        self._write_token = write_token or os.environ.get("EVENT_WRITE_TOKEN", "")
        self.timeout = timeout
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Signing
    # ------------------------------------------------------------------

    def _sign(self, body: bytes) -> Dict[str, str]:
        """Generate HMAC-SHA256 signature headers."""
        timestamp = str(int(time.time()))
        message = f"{timestamp}.".encode() + body
        signature = hmac.new(self._webhook_secret, message, hashlib.sha256).hexdigest()
        return {
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature,
        }

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def send_event(
        self,
        event_type: str,
        data: Dict[str, Any],
        source: str = "internal",
    ) -> Dict[str, Any]:
        """
        POST a signed event to /webhook.

        Args:
            event_type: One of market | bot | system | mission
            data: Event payload dict
            source: Originating service name

        Returns:
            {"status": "received", "event_id": "..."}

        Raises:
            WebhookClientError on failure
        """
        payload = {"type": event_type, "data": data, "source": source}
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
        if self._webhook_secret:
            headers.update(self._sign(body))

        resp = self._session.post(
            f"{self.base_url}/webhook",
            data=body,
            headers=headers,
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise WebhookClientError(f"POST /webhook failed {resp.status_code}: {resp.text}")
        return resp.json()

    def get_events(
        self,
        event_type: str = None,
        unconsumed_only: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        GET /events with optional filters.

        Returns:
            List of event dicts
        """
        params = {"limit": limit}
        if event_type:
            params["event_type"] = event_type
        if unconsumed_only:
            params["unconsumed_only"] = "true"

        headers = {}
        if self._read_token:
            headers["Authorization"] = f"Bearer {self._read_token}"

        resp = self._session.get(
            f"{self.base_url}/events",
            params=params,
            headers=headers,
            timeout=self.timeout,
        )
        if resp.status_code == 401:
            raise WebhookClientError("GET /events: invalid or missing read token")
        if resp.status_code != 200:
            raise WebhookClientError(f"GET /events failed {resp.status_code}: {resp.text}")
        return resp.json().get("events", [])

    def consume_event(self, event_id: str) -> Dict[str, Any]:
        """Mark an event as consumed."""
        headers = {}
        if self._read_token:
            headers["Authorization"] = f"Bearer {self._read_token}"

        resp = self._session.post(
            f"{self.base_url}/events/{event_id}/consume",
            headers=headers,
            timeout=self.timeout,
        )
        if resp.status_code == 401:
            raise WebhookClientError("POST /events/consume: invalid or missing read token")
        if resp.status_code == 404:
            raise WebhookClientError(f"Event {event_id} not found")
        if resp.status_code != 200:
            raise WebhookClientError(f"consume failed {resp.status_code}: {resp.text}")
        return resp.json()

    def clear_consumed(self) -> Dict[str, Any]:
        """Delete all consumed events (requires write token)."""
        headers = {}
        if self._write_token:
            headers["Authorization"] = f"Bearer {self._write_token}"

        resp = self._session.delete(
            f"{self.base_url}/events",
            headers=headers,
            timeout=self.timeout,
        )
        if resp.status_code == 401:
            raise WebhookClientError("DELETE /events: invalid or missing write token")
        if resp.status_code != 200:
            raise WebhookClientError(f"clear_consumed failed {resp.status_code}: {resp.text}")
        return resp.json()

    def health(self) -> Dict[str, Any]:
        """Check webhook listener health."""
        resp = self._session.get(f"{self.base_url}/health", timeout=self.timeout)
        return resp.json()
