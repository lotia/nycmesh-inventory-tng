"""Settings read from an environment a test gives."""

from datetime import UTC, datetime, timedelta

from inventory_tng.core.settings import Settings


def settings(**environ: str) -> Settings:
    """Settings.from_environ with `environ` and a database URL, which every
    Settings needs."""
    return Settings.from_environ({"DATABASE_URL": "postgresql://db/x", **environ})


def window() -> str:
    """A LOG_REDACTION_OFF_UNTIL or TRACE_REDACTION_OFF_UNTIL an hour away."""
    return (datetime.now(UTC) + timedelta(hours=1)).isoformat()
