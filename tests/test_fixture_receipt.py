"""Validate the server receipt metadata of the three fixed behavior cases."""

# 세 고정 사건의 서버 수신 시각과 이벤트 허용 경계를 검증한다.

import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path


FIXTURES = Path(__file__).resolve().parents[1] / "fds_agent" / "fixtures"
CASE_FILES = (
    "normal_transfer.json",
    "repeated_without_hesitation_transfer.json",
    "suspicious_behavior_transfer.json",
)


def event_in_receipt_window(occurred: datetime, received: datetime) -> bool:
    return received - timedelta(minutes=30) <= occurred <= received + timedelta(minutes=5)


def flow_in_validity_window(first: datetime, received: datetime) -> bool:
    return first <= received <= first + timedelta(minutes=30)


class FixtureReceiptTest(unittest.TestCase):
    def test_fixed_cases_satisfy_event_api_time_limits(self):
        for name in CASE_FILES:
            with self.subTest(name=name):
                case = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
                raw = case["rawBehavior"]
                receipt = raw["serverReceipt"]
                first = datetime.fromisoformat(receipt["firstReceivedAt"])
                received = datetime.fromisoformat(receipt["finalBatchReceivedAt"])

                self.assertIsNotNone(first.utcoffset())
                self.assertIsNotNone(received.utcoffset())
                # Each fixed case sends its complete flow in one final batch.
                self.assertEqual(first, received)
                self.assertTrue(flow_in_validity_window(first, received))

                batch = raw["finalBatch"]
                self.assertEqual(set(batch), {"events", "confirmActiveSeconds"})
                for event in batch["events"]:
                    occurred = datetime.fromisoformat(event["occurredAt"])
                    self.assertIsNotNone(occurred.utcoffset())
                    self.assertTrue(event_in_receipt_window(occurred, received))

                requested = datetime.fromisoformat(
                    case["policyInput"]["currentUnexecutedRequest"]["requestedAt"]
                )
                self.assertLessEqual(received, requested)

    def test_time_boundaries_are_inclusive(self):
        received = datetime.fromisoformat("2026-11-03T13:00:00+09:00")
        self.assertTrue(event_in_receipt_window(received - timedelta(minutes=30), received))
        self.assertTrue(event_in_receipt_window(received + timedelta(minutes=5), received))
        self.assertFalse(event_in_receipt_window(received - timedelta(minutes=30, milliseconds=1), received))
        self.assertFalse(event_in_receipt_window(received + timedelta(minutes=5, milliseconds=1), received))
        self.assertTrue(flow_in_validity_window(received, received + timedelta(minutes=30)))
        self.assertFalse(flow_in_validity_window(received, received + timedelta(minutes=30, milliseconds=1)))


if __name__ == "__main__":
    unittest.main()
