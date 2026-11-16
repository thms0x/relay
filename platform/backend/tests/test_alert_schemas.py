import unittest

from pydantic import ValidationError

from sentinelops.incidents.schemas import AlertManagerWebhook, AltertManagerAlert


def alert_payload(status="firing", **changes):
    payload = {
        "status": status,
        "fingerprint": "checkout-alert",
        "labels": {
            "alertname": "HighErrors",
            "service": "checkout",
            "severity": "critical",
        },
        "annotations": {"summary": "Errors increased"},
        "startsAt": "2026-11-15T10:00:00Z",
    }
    if status == "resolved":
        payload["endsAt"] = "2026-11-15T10:05:00Z"
    return payload | changes


class AlertSchemaTests(unittest.TestCase):
    def test_only_known_statuses_are_accepted(self):
        for status in ("unknown", "open", "FIRING", ""):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                AltertManagerAlert.model_validate(alert_payload(status))
            with (
                self.subTest(webhook_status=status),
                self.assertRaises(ValidationError),
            ):
                AlertManagerWebhook(status=status, alerts=[])

    def test_naive_timestamps_are_rejected(self):
        for field in ("startsAt", "endsAt"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                AltertManagerAlert.model_validate(
                    alert_payload("resolved", **{field: "2026-11-15T10:00:00"})
                )

    def test_database_string_limits(self):
        for name, limit in (("alertname", 255), ("service", 100), ("severity", 50)):
            with self.subTest(label=name):
                AltertManagerAlert.model_validate(
                    alert_payload(labels={name: "é" * limit})
                )
                with self.assertRaises(ValidationError):
                    AltertManagerAlert.model_validate(
                        alert_payload(labels={name: "x" * (limit + 1)})
                    )
        AltertManagerAlert.model_validate(alert_payload(fingerprint="f" * 128))
        for fingerprint in ("", "f" * 129):
            with (
                self.subTest(fingerprint=fingerprint),
                self.assertRaises(ValidationError),
            ):
                AltertManagerAlert.model_validate(
                    alert_payload(fingerprint=fingerprint)
                )

    def test_resolution_requires_a_real_end_at_or_after_start(self):
        for end in (None, "0001-01-01T00:00:00Z", "2026-11-15T09:59:59Z"):
            with self.subTest(end=end), self.assertRaises(ValidationError):
                AltertManagerAlert.model_validate(alert_payload("resolved", endsAt=end))

    def test_firing_allows_absent_or_zero_end_and_retains_real_end(self):
        for end in (None, "0001-01-01T00:00:00Z"):
            self.assertIsNone(
                AltertManagerAlert.model_validate(alert_payload(endsAt=end)).endsAt
            )
        alert = AltertManagerAlert.model_validate(
            alert_payload(endsAt="2026-11-15T10:05:00Z")
        )
        self.assertIsNotNone(alert.endsAt)

    def test_equivalent_timezones_identify_the_same_start(self):
        utc = AltertManagerAlert.model_validate(alert_payload())
        offset = AltertManagerAlert.model_validate(
            alert_payload(startsAt="2026-11-15T11:00:00+01:00")
        )
        self.assertEqual(utc.startsAt, offset.startsAt)
