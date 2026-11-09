import asyncio
import json
import unittest

import httpx
from fastapi.testclient import TestClient

from fds_agent.api import INVESTIGATION_PATH, PATH, create_app


INCOMING = "investigation-test-token"
OUTGOING = "agent-tool-test-token"
SCORE = "score-test-token"
JOB = {
    "investigationId": "inv-123", "transferHoldId": 123, "policyCode": "A",
    "policyEvidence": {"count10m": 3, "amount10m": 1500000},
    "behaviorSummary": {"backCount": 1, "amountRevisionCount": 2,
        "confirmActiveSeconds": 71, "behaviorScoreStatus": "AVAILABLE",
        "behaviorRiskScore": 0.81, "modelVersion": "test-model",
        "featureVersion": "p6-behavior-v1"},
    "transferSummary": {"amount": 500000, "recipientAccountMasked": "***-**-1234"},
}


class MockBackend:
    def __init__(self, *, two=False, tool_error=False, report_error=False, slow=False):
        self.two, self.tool_error, self.report_error, self.slow = two, tool_error, report_error, slow
        self.paths = []
        self.report = None
        self.expected_tool_timeout = 5.0

    async def __call__(self, request):
        self.paths.append(request.url.path)
        assert request.headers["Authorization"] == f"Bearer {OUTGOING}"
        assert request.extensions["timeout"]["read"] == self.expected_tool_timeout
        if self.slow:
            await asyncio.sleep(0.1)
        if self.tool_error and request.method == "GET":
            return httpx.Response(500, json={"code": "FDS9001", "data": None})
        if request.url.path.endswith("/history"):
            items = [{"refId": 101, "amount": 500000,
                      "transferredAt": "2026-11-03T12:55:00+09:00",
                      "recipientAccountMasked": "***-**-1234"}]
            if self.two:
                items.append({**items[0], "refId": 102})
            data = {"transferHoldId": 123, "items": items, "hasMore": False}
        elif request.url.path.endswith("/recipient-context"):
            data = {"transferHoldId": 123, "hasSucceededBeforeWindow": False,
                    "firstSucceededAt": "2026-11-03T12:55:00+09:00",
                    "otherWithdrawalAccountCount": 1}
        elif request.url.path.endswith("/report"):
            assert request.headers["Idempotency-Key"] == "inv-123"
            self.report = json.loads(request.content)
            if self.report_error:
                return httpx.Response(500, json={"code": "FDS9001", "data": None})
            data = {"investigationId": "inv-123", "status": "COMPLETED"}
        else:
            raise AssertionError("Unexpected BE path")
        return httpx.Response(200, json={"code": "0000", "message": "ok", "data": data})


def client(backend, *, timeout=60, tool_timeout=5.0):
    backend.expected_tool_timeout = tool_timeout
    app = create_app(service_token=SCORE, investigation_token=INCOMING,
        agent_token=OUTGOING, be_base_url="http://be.test",
        agent_transport=httpx.MockTransport(backend), investigation_timeout_seconds=timeout,
        tool_timeout_seconds=tool_timeout)
    return TestClient(app)


class InvestigationApiTests(unittest.TestCase):
    def post(self, app, body=JOB, token=INCOMING):
        return app.post(INVESTIGATION_PATH, headers={"Authorization": f"Bearer {token}"}, json=body)

    def test_second_tool_not_needed_and_no_score(self):
        backend = MockBackend()
        app = client(backend)
        for status in ("UNAVAILABLE", "PENDING"):
            no_score = {**JOB, "behaviorSummary": {**JOB["behaviorSummary"],
                "behaviorScoreStatus": status, "behaviorRiskScore": None,
                "modelVersion": None, "featureVersion": None}}
            response = self.post(app, no_score)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"]["status"], "COMPLETED")
        self.assertEqual(len(backend.paths), 4)
        self.assertFalse(any(path.endswith("recipient-context") for path in backend.paths))
        self.assertFalse(any("behavior-score" in path for path in backend.paths))
        self.assertEqual(backend.report["secondaryFindings"], [])

    def test_second_tool_and_evidence(self):
        backend = MockBackend(two=True)
        response = self.post(client(backend))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(backend.paths), 3)
        self.assertTrue(backend.paths[1].endswith("recipient-context"))
        findings = backend.report["secondaryFindings"]
        self.assertEqual(findings[0]["code"], "REGULAR_SPLIT_AMOUNTS")
        self.assertEqual(findings[0]["evidenceTransferIds"], [101, 102])
        self.assertEqual(findings[1]["code"], "MULTIPLE_SOURCE_ACCOUNTS")
        self.assertEqual(findings[1]["evidenceTransferIds"], [])
        self.assertTrue(any("집계만 조회" in item for item in backend.report["missingInformation"]))
        self.assertLessEqual(len(json.dumps(backend.report, ensure_ascii=False).encode()), 16384)

    def test_authentication_and_bad_input(self):
        backend = MockBackend()
        app = client(backend)
        self.assertEqual(self.post(app, token=SCORE).status_code, 401)
        self.assertEqual(app.post(INVESTIGATION_PATH, json=JOB).status_code, 401)
        self.assertEqual(self.post(app, {**JOB, "transferHoldId": 0}).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "123456789"}}).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "123456789*"}}).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "****12345"}}).status_code, 400)
        self.assertEqual(backend.paths, [])
        # Existing score route still has its separate token.
        self.assertEqual(app.post(PATH, headers={"Authorization": f"Bearer {INCOMING}"}, json={}).status_code, 401)

    def test_tool_error_and_report_failure(self):
        backend = MockBackend(tool_error=True)
        self.assertEqual(self.post(client(backend)).status_code, 502)
        self.assertIsNone(backend.report)
        backend = MockBackend(report_error=True)
        self.assertEqual(self.post(client(backend)).status_code, 502)
        self.assertEqual(backend.report["status"], "COMPLETED")

    def test_attempt_timeout(self):
        backend = MockBackend(slow=True)
        response = self.post(client(backend, timeout=0.01))
        self.assertEqual(response.status_code, 504)
        self.assertIsNone(backend.report)

    def test_tool_timeout(self):
        backend = MockBackend(slow=True)
        response = self.post(client(backend, tool_timeout=0.01))
        self.assertEqual(response.status_code, 502)
        self.assertIsNone(backend.report)


if __name__ == "__main__":
    unittest.main()
