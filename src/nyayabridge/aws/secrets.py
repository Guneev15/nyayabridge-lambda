"""AWS Secrets Manager / SSM secret resolver with safe fallback for sandbox tests."""

from __future__ import annotations

import json
from typing import Any

import boto3


class SecretsResolver:
    """Fetches portal credentials and HMAC keys from AWS Secrets Manager without logging values."""

    def __init__(
        self,
        *,
        region_name: str = "ap-south-1",
        secrets_client: Any | None = None,
    ) -> None:
        self._client = secrets_client or boto3.client("secretsmanager", region_name=region_name)
        self._cache: dict[str, dict[str, Any]] = {}

    def get_json_secret(self, secret_id: str) -> dict[str, Any]:
        if secret_id in self._cache:
            return self._cache[secret_id]
        resp = self._client.get_secret_value(SecretId=secret_id)
        raw = resp.get("SecretString") or "{}"
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError(f"Secret '{secret_id}' must decode to a JSON object.")
        self._cache[secret_id] = parsed
        return parsed
