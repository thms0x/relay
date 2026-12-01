import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from relay.investigations.automatic import automatic_investigation


class AutomaticInvestigationWindowTests(unittest.TestCase):
    def setUp(self):
        self.received_at = datetime(2026, 11, 15, 10, 10, tzinfo=timezone.utc)
        self.alert_id = uuid4()

    def payload(self, started_at):
        return automatic_investigation(
            SimpleNamespace(id=self.alert_id, started_at=started_at), self.received_at
        )

    def test_recent_alert_includes_five_minutes_before_start(self):
        payload = self.payload(self.received_at - timedelta(minutes=2))
        self.assertEqual(payload.alert_ids, [self.alert_id])
        self.assertEqual(payload.window_start, self.received_at - timedelta(minutes=7))
        self.assertEqual(payload.window_end, self.received_at)

    def test_delayed_alert_is_capped_at_thirty_minutes(self):
        payload = self.payload(self.received_at - timedelta(days=1))
        self.assertEqual(payload.window_start, self.received_at - timedelta(minutes=30))

    def test_future_start_uses_receipt_time(self):
        payload = self.payload(self.received_at + timedelta(minutes=1))
        self.assertEqual(payload.window_start, self.received_at - timedelta(minutes=5))


if __name__ == "__main__":
    unittest.main()
