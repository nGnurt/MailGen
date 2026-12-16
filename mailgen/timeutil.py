from datetime import datetime, timedelta, timezone


def now(delta: timedelta = timedelta()) -> str:
    """Current UTC time (plus `delta`) as ISO-8601, the format every table stores."""
    return (datetime.now(timezone.utc) + delta).isoformat()


def shift(iso: str, delta: timedelta) -> str:
    """An ISO-8601 timestamp moved by `delta`, in the same UTC format as `now()`."""
    return (datetime.fromisoformat(iso).astimezone(timezone.utc) + delta).isoformat()
