from datetime import datetime, timedelta, timezone


def now(delta: timedelta = timedelta()) -> str:
    """Current UTC time (plus `delta`) as ISO-8601, the format every table stores."""
    return (datetime.now(timezone.utc) + delta).isoformat()
