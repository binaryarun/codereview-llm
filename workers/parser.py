import json
import re
from pydantic import BaseModel, ValidationError
from typing import Optional


class ReviewFinding(BaseModel):
    line_start: Optional[int] = 0
    line_end: Optional[int] = 0
    severity: str = "info"
    category: str = "style"
    comment: str
    suggestion: Optional[str] = ""


def clean_response(raw: str) -> str:
    """
    Strip markdown fences and whitespace from LLM response.
    Handles ```json ... ``` and ``` ... ``` wrapping.
    """
    raw = raw.strip()

    # Remove ```json or ``` fences
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    return raw.strip()


def parse_response(raw: str) -> list[ReviewFinding]:
    """
    Parse raw LLM response into a list of ReviewFinding objects.
    Falls back to a single info finding if parsing fails.
    """
    if not raw or not raw.strip():
        return []

    cleaned = clean_response(raw)

    try:
        data = json.loads(cleaned)

        # Handle both array and single object responses
        if isinstance(data, dict):
            data = [data]

        if not isinstance(data, list):
            raise ValueError("Response is not a JSON array")

        findings = []
        for item in data:
            try:
                findings.append(ReviewFinding(**item))
            except (ValidationError, TypeError):
                # Skip malformed individual items — do not crash the whole parse
                continue

        return findings

    except (json.JSONDecodeError, ValueError):
        # Fallback — return raw text as a single info finding
        return [
            ReviewFinding(
                line_start=0,
                line_end=0,
                severity="info",
                category="style",
                comment=cleaned,
                suggestion="",
            )
        ]