"""6 MB AWS Lambda synchronous payload guard with automatic S3 presigned-URL offload."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

import boto3


class PayloadGuard:
    """Prevents Lambda/API Gateway 6 MB payload errors by offloading large PDFs/responses to S3."""

    def __init__(
        self,
        bucket_name: str,
        *,
        max_bytes: int = 5_500_000,
        region_name: str = "ap-south-1",
        s3_client: Any | None = None,
        presign_ttl_seconds: int = 300,
    ) -> None:
        self.bucket_name = bucket_name
        self.max_bytes = max_bytes
        self.presign_ttl_seconds = presign_ttl_seconds
        self._s3 = s3_client or boto3.client("s3", region_name=region_name)

    def maybe_offload_pdf(
        self,
        *,
        portal: str,
        case_ref: str,
        pdf_bytes: bytes,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        """Return inline base64 when under threshold; otherwise upload to S3 and return a presigned URL."""
        b64_payload = base64.b64encode(pdf_bytes).decode("ascii")
        candidate = {
            **metadata,
            "pdf_size_bytes": len(pdf_bytes),
            "pdf_base64": b64_payload,
            "offloaded_to_s3": False,
        }
        serialized_size = len(json.dumps(candidate).encode("utf-8"))
        if serialized_size <= self.max_bytes:
            return candidate

        object_key = f"orders/{portal}/{case_ref}/{uuid.uuid4().hex}.pdf"
        self._s3.put_object(
            Bucket=self.bucket_name,
            Key=object_key,
            Body=pdf_bytes,
            ContentType="application/pdf",
            ServerSideEncryption="AES256",
        )
        presigned = self._s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket_name, "Key": object_key},
            ExpiresIn=self.presign_ttl_seconds,
        )
        return {
            **metadata,
            "pdf_size_bytes": len(pdf_bytes),
            "offloaded_to_s3": True,
            "s3_bucket": self.bucket_name,
            "s3_key": object_key,
            "presigned_url": presigned,
            "note": f"Payload ({serialized_size} B) exceeded {self.max_bytes} B threshold; offloaded to S3.",
        }
