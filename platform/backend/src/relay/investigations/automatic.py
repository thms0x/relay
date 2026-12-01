"""Build a bounded investigation window for a newly opened firing alert."""

from datetime import datetime, timedelta

from relay.alerts.schemas import Alert
from relay.investigations.schemas import CreateInvestigation


def automatic_investigation(alert: Alert, received_at: datetime) -> CreateInvestigation:
    # Keep a short pre-alert baseline and cap delayed deliveries at 30 minutes.
    window_start = max(
        min(alert.started_at or received_at, received_at),
        received_at - timedelta(minutes=25),
    ) - timedelta(minutes=5)
    return CreateInvestigation(
        alert_ids=[alert.id], window_start=window_start, window_end=received_at
    )
