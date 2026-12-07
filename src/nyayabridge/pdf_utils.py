"""PyMuPDF (`fitz`) utilities for court order PDF extraction and verification."""

from __future__ import annotations

import re
from typing import Any

import pymupdf as fitz


def extract_order_metadata(pdf_bytes: bytes) -> dict[str, Any]:
    """Extract page count, CNR/case numbers, dates, and first-page preview from a court order PDF."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        full_text_parts: list[str] = []
        for page in doc:
            full_text_parts.append(page.get_text("text"))
        full_text = "\n".join(full_text_parts).strip()

        cnr_match = re.search(r"\b[A-Z]{4}\d{12}\b", full_text)
        date_match = re.search(r"\b(\d{2}[-/]\d{2}[-/]\d{4})\b", full_text)
        return {
            "page_count": doc.page_count,
            "detected_cnr": cnr_match.group(0) if cnr_match else None,
            "detected_date": date_match.group(1) if date_match else None,
            "text_preview": full_text[:280],
        }
    finally:
        doc.close()


def create_sample_order_pdf(
    cnr: str, order_date: str, body_text: str, extra_padding_bytes: int = 0
) -> bytes:
    """Create a valid PDF document in memory via PyMuPDF (used for sandbox/6MB offload tests)."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), f"COURT ORDER\nCNR: {cnr}\nDate: {order_date}\n\n{body_text}")
    if extra_padding_bytes > 0:
        # Insert harmless PDF stream comment padding to test 6MB Lambda payload guard
        raw = doc.tobytes()
        doc.close()
        return raw + (b"\n%" + b"A" * extra_padding_bytes)
    raw = doc.tobytes()
    doc.close()
    return raw
