"""Low-level value cleaning helpers shared by validation and transformation."""

from datetime import datetime, date
import re
from typing import Any, Optional


def clean_text(value: Any) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"[\t\r\n]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def title_name(value: Any) -> str:
    text = clean_text(value)
    return " ".join(part.capitalize() for part in text.split(" "))


def parse_price(value: Any) -> int | float | None:
    """Preserve paise and reject ranges or ambiguous separators instead of joining digits."""
    text = clean_text(value)
    match = re.fullmatch(
        r"(?:₹|Rs\.?|INR)?\s*(-?(?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?)"
        r"\s*(?:(?:/|per\b)\s*[^/]+|kg|quintal|tonne|ton)?",
        text, re.IGNORECASE,
    )
    if not match:
        return None
    number = match[1].replace(",", "")
    if len(number) > 18:
        return None
    return float(number) if "." in number else int(number)


def parse_date(value: Any) -> Optional[str]:
    text = clean_text(value)
    if not text:
        return None
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    # If text starts with YYYY-MM-DD
    iso_match = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if iso_match:
        try:
            return date.fromisoformat(iso_match.group(1)).isoformat()
        except ValueError:
            return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None
