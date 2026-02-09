"""Time utilities for consistent UTC handling.

All timestamps in this project are in UTC. This module provides utilities
for creating, formatting, and converting timestamps consistently.
"""

from datetime import datetime, timezone
from typing import Union

# Standard format for display
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DATE_FORMAT = "%Y-%m-%d"


def utc_now() -> datetime:
    """Get current UTC time as timezone-aware datetime."""
    return datetime.now(timezone.utc)


def to_utc(dt: datetime) -> datetime:
    """Convert datetime to UTC.
    
    If naive (no timezone), assumes it's already UTC and adds timezone info.
    If aware, converts to UTC.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def from_timestamp_ms(ts_ms: Union[int, float]) -> datetime:
    """Convert milliseconds timestamp to UTC datetime."""
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)


def from_timestamp(ts: Union[int, float]) -> datetime:
    """Convert seconds timestamp to UTC datetime."""
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def to_timestamp_ms(dt: datetime) -> int:
    """Convert datetime to milliseconds timestamp."""
    return int(to_utc(dt).timestamp() * 1000)


def format_datetime(dt: datetime, fmt: str = DATETIME_FORMAT) -> str:
    """Format datetime to string (always displays UTC time).
    
    Converts to UTC if needed before formatting.
    """
    utc_dt = to_utc(dt)
    return utc_dt.strftime(fmt)


def format_date(dt: datetime) -> str:
    """Format datetime to date string (YYYY-MM-DD)."""
    return format_datetime(dt, DATE_FORMAT)


def format_datetime_utc(dt: datetime) -> str:
    """Format datetime with UTC suffix: YYYY-MM-DD HH:MM:SS UTC"""
    return format_datetime(dt) + " UTC"


def parse_date(date_str: str) -> datetime:
    """Parse date string (YYYY-MM-DD) to UTC datetime at 00:00:00."""
    dt = datetime.strptime(date_str, DATE_FORMAT)
    return dt.replace(tzinfo=timezone.utc)


def parse_datetime(dt_str: str) -> datetime:
    """Parse datetime string to UTC datetime."""
    dt = datetime.strptime(dt_str, DATETIME_FORMAT)
    return dt.replace(tzinfo=timezone.utc)
