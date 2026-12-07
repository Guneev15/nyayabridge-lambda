"""HMAC-authenticated bridge client for the Node.js DSC / e-Sign backend service."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import requests


def compute_hmac_signature(secret: str, timestamp: str, body_bytes: bytes) -> str:
    """Compute `HMAC-SHA256` signature over `<timestamp>.<body_bytes>`."""
    msg = f"{timestamp}.".encode() + body_bytes
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


class DscBridgeClient:
    """Calls the Node.js DSC / e-Sign service with HMAC auth and dry-run / confirmation safety."""

    def __init__(
        self,
        base_url: str,
        hmac_secret: str,
        *,
        timeout_seconds: float = 10.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.hmac_secret = hmac_secret
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()

    def sign_filing_digest(
        self,
        *,
        portal: str,
        tenant_id: str,
        document_sha256: str,
        signer_pan: str,
        dry_run: bool = True,
        confirm_irreversible: bool = False,
    ) -> dict[str, Any]:
        """Request a DSC signature challenge or execute PKCS#7 signing on the Node.js service."""
        payload = {
            "portal": portal,
            "tenant_id": tenant_id,
            "document_sha256": document_sha256,
            "signer_pan": signer_pan,
            "dry_run": dry_run,
            "confirm_irreversible": confirm_irreversible,
        }
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ts = str(int(time.time()))
        sig = compute_hmac_signature(self.hmac_secret, ts, body)
        resp = self.session.post(
            f"{self.base_url}/internal/dsc/sign",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Nyaya-Timestamp": ts,
                "X-Nyaya-Signature": sig,
            },
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        return dict(resp.json())
