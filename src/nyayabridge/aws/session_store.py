"""Stateless session persistence in DynamoDB for multi-step portal auth across Lambda invocations."""

from __future__ import annotations

import json
import time
from typing import Any

import boto3
from pydantic import BaseModel, Field


class PortalSessionState(BaseModel):
    """Serialized portal session state stored in DynamoDB (never in Lambda process memory)."""

    session_key: str
    portal: str
    tenant_id: str
    cookies: dict[str, str] = Field(default_factory=dict)
    csrf_token: str | None = None
    bearer_token: str | None = None
    authenticated: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)
    updated_at: int = Field(default_factory=lambda: int(time.time()))
    ttl_epoch: int = Field(default_factory=lambda: int(time.time()) + 1800)


class DynamoSessionStore:
    """Persists and restores `PortalSessionState` across stateless AWS Lambda invocations."""

    def __init__(
        self,
        table_name: str,
        *,
        region_name: str = "ap-south-1",
        ttl_seconds: int = 1800,
        dynamodb_resource: Any | None = None,
    ) -> None:
        self.table_name = table_name
        self.ttl_seconds = ttl_seconds
        self._ddb = dynamodb_resource or boto3.resource("dynamodb", region_name=region_name)
        self._table = self._ddb.Table(table_name)

    @staticmethod
    def build_key(portal: str, tenant_id: str) -> str:
        return f"{portal}#{tenant_id}"

    def load(self, portal: str, tenant_id: str) -> PortalSessionState | None:
        key = self.build_key(portal, tenant_id)
        resp = self._table.get_item(Key={"session_key": key})
        item = resp.get("Item")
        if not item:
            return None
        now = int(time.time())
        if int(item.get("ttl_epoch", 0)) < now:
            return None
        return PortalSessionState(
            session_key=item["session_key"],
            portal=item["portal"],
            tenant_id=item["tenant_id"],
            cookies=json.loads(item.get("cookies_json", "{}")),
            csrf_token=item.get("csrf_token"),
            bearer_token=item.get("bearer_token"),
            authenticated=bool(item.get("authenticated", False)),
            extra=json.loads(item.get("extra_json", "{}")),
            updated_at=int(item.get("updated_at", now)),
            ttl_epoch=int(item.get("ttl_epoch", now + self.ttl_seconds)),
        )

    def save(self, state: PortalSessionState) -> PortalSessionState:
        now = int(time.time())
        state.updated_at = now
        state.ttl_epoch = now + self.ttl_seconds
        item: dict[str, Any] = {
            "session_key": state.session_key,
            "portal": state.portal,
            "tenant_id": state.tenant_id,
            "cookies_json": json.dumps(state.cookies),
            "authenticated": state.authenticated,
            "extra_json": json.dumps(state.extra),
            "updated_at": state.updated_at,
            "ttl_epoch": state.ttl_epoch,
        }
        if state.csrf_token is not None:
            item["csrf_token"] = state.csrf_token
        if state.bearer_token is not None:
            item["bearer_token"] = state.bearer_token
        self._table.put_item(Item=item)
        return state

    def delete(self, portal: str, tenant_id: str) -> None:
        self._table.delete_item(Key={"session_key": self.build_key(portal, tenant_id)})
