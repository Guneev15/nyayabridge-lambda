"""Configuration models for sandbox vs live portal adapter execution."""

from __future__ import annotations

import os
from enum import Enum

from pydantic import BaseModel, Field


class ExecutionMode(str, Enum):
    """Execution mode driven by environment/config without code changes."""

    SANDBOX = "sandbox"
    LIVE = "live"


class BridgeConfig(BaseModel):
    """Runtime configuration resolved from Lambda environment variables."""

    mode: ExecutionMode = ExecutionMode.SANDBOX
    aws_region: str = "ap-south-1"
    dynamodb_session_table: str = "nyayabridge-portal-sessions"
    secrets_prefix: str = "nyayabridge/portals"
    s3_artifact_bucket: str = "nyayabridge-pdf-artifacts"
    max_sync_payload_bytes: int = 5_500_000  # Safe margin below AWS Lambda 6 MB (6,291,456 B) limit
    http_timeout_seconds: float = 15.0
    dsc_bridge_url: str = "http://127.0.0.1:4100"
    dsc_hmac_secret_name: str = "nyayabridge/dsc-hmac"
    session_ttl_seconds: int = Field(default=1800, ge=60)

    @classmethod
    def from_env(cls) -> BridgeConfig:
        return cls(
            mode=ExecutionMode(os.environ.get("NYAYA_MODE", "sandbox").lower()),
            aws_region=os.environ.get("AWS_REGION", "ap-south-1"),
            dynamodb_session_table=os.environ.get(
                "DYNAMODB_SESSION_TABLE", "nyayabridge-portal-sessions"
            ),
            secrets_prefix=os.environ.get("SECRETS_PREFIX", "nyayabridge/portals"),
            s3_artifact_bucket=os.environ.get("S3_ARTIFACT_BUCKET", "nyayabridge-pdf-artifacts"),
            max_sync_payload_bytes=int(os.environ.get("MAX_SYNC_PAYLOAD_BYTES", str(5_500_000))),
            http_timeout_seconds=float(os.environ.get("HTTP_TIMEOUT_SECONDS", "15.0")),
            dsc_bridge_url=os.environ.get("DSC_BRIDGE_URL", "http://127.0.0.1:4100"),
            dsc_hmac_secret_name=os.environ.get("DSC_HMAC_SECRET_NAME", "nyayabridge/dsc-hmac"),
            session_ttl_seconds=int(os.environ.get("SESSION_TTL_SECONDS", "1800")),
        )
