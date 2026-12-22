"""Time helpers, kept in one place so tools and prompts agree."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo


def now_in(tz_name: str) -> datetime:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
    return datetime.now(tz)


def human_now(tz_name: str) -> str:
    dt = now_in(tz_name)
    # %A and %d keep it readable in both Arabic and English output.
    return dt.strftime("%A %Y-%m-%d %H:%M (%Z)")
