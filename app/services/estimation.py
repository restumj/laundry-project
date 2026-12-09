import re
from datetime import date, timedelta
from typing import Iterable, Optional

DEFAULT_ESTIMATION_DAYS = 0

_DAYS = re.compile(r"(\d+)\s*hari", re.IGNORECASE)
_HOURS = re.compile(r"(\d+)\s*jam", re.IGNORECASE)


def parse_duration_days(variant: Optional[str]) -> Optional[int]:
    text = variant or ""
    # days
    match = _DAYS.search(text)
    if match:
        return int(match.group(1))
    # hours
    match = _HOURS.search(text)
    if match:
        return int(match.group(1)) // 24
    return None


def estimate_date(today: date, variants: Iterable[str]) -> date:
    days = [d for d in (parse_duration_days(v) for v in variants) if d is not None]
    return today + timedelta(days=max(days) if days else DEFAULT_ESTIMATION_DAYS)