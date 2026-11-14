import asyncio
import io
import json
import logging
import unittest

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from fds_agent.api import INVESTIGATION_PATH, PATH, create_app
from fds_agent.investigation import (
    AgentInput, BehaviorSummary, Finding, HistoryData, Report, ReportFailure, ServerTools,
    ToolBudgetFailure, ToolConnectionFailure, ToolHttpFailure,
    ToolResponseFailure, ToolTimeoutFailure, validate_report,
)


INCOMING = "investigation-test-token"
OUTGOING = "agent-tool-test-token"
SCORE = "score-test-token"
JOB = {
    "investigationId": "inv-123", "transferHoldId": 123, "attemptNo": 1,
    "policyCode": "A",
    "policyEvidence": {"count10m": 3, "amount10m": 1500000},
    "behaviorSummary": {"backCount": 2, "amountRevisionCount": 2,
        "confirmActiveSeconds": 71, "behaviorScoreStatus": "AVAILABLE",
        "behaviorRiskScore": 0.81, "modelVersion": "test-model",
        "featureVersion": "p6-behavior-v1"},
    "transferSummary": {"amount": 500000, "recipientAccountMasked": "***-**-1234"},
}


class MockBackend:
    def __init__(self, *, two=False, empty=False, has_more=False,
                 nonconsecutive_repeat=False,
                 unmasked_history=False, invalid_history_time=False,
                 invalid_recipient_time=False, tool_error=False,
                 report_error=False, report_slow=False, slow=False,
                 tool_status=None, connect_error=False, non_json=False,
                 bad_envelope=False, history_extra=False,
                 history_missing=False, history_bad_type=False,
                 history_hold_id=123, recipient_hold_id=123,
                 report_connect_error=False, report_non_json=False,
                 report_bad_envelope=False, report_status=None,
                 ack_id="inv-123", ack_status="COMPLETED"):
        self.two, self.tool_error, self.report_error, self.slow = two, tool_error, report_error, slow
        self.empty, self.has_more, self.unmasked_history = empty, has_more, unmasked_history
        self.nonconsecutive_repeat = nonconsecutive_repeat
        self.invalid_history_time = invalid_history_time
        self.invalid_recipient_time = invalid_recipient_time
        self.report_slow = report_slow
        self.tool_status, self.connect_error = tool_status, connect_error
        self.non_json, self.bad_envelope = non_json, bad_envelope
        self.history_extra = history_extra
        self.history_missing, self.history_bad_type = history_missing, history_bad_type
        self.history_hold_id, self.recipient_hold_id = history_hold_id, recipient_hold_id
        self.report_connect_error = report_connect_error
        self.report_non_json, self.report_bad_envelope = report_non_json, report_bad_envelope
        self.report_status = report_status
        self.ack_id, self.ack_status = ack_id, ack_status
        self.paths = []
        self.queries = []
        self.idempotency_keys = []
        self.report = None
        self.expected_tool_timeout = 5.0

    async def __call__(self, request):
        self.paths.append(request.url.path)
        self.queries.append(dict(request.url.params))
        assert request.headers["Authorization"] == f"Bearer {OUTGOING}"
        assert request.extensions["timeout"]["read"] == self.expected_tool_timeout
        if self.slow or (self.report_slow and request.url.path.endswith("/report")):
            await asyncio.sleep(0.1)
        if self.report_connect_error and request.url.path.endswith("/report"):
            raise httpx.ConnectError("report unavailable", request=request)
        if self.connect_error and request.method == "GET":
            raise httpx.ConnectError("tool unavailable", request=request)
        if self.tool_status is not None and request.method == "GET":
            return httpx.Response(self.tool_status, json={"code": "FDS9001", "data": None})
        if self.non_json and request.method == "GET":
            return httpx.Response(200, text="not-json")
        if self.bad_envelope and request.method == "GET":
            return httpx.Response(200, json={"code": "0000", "data": []})
        if self.tool_error and request.method == "GET":
            return httpx.Response(500, json={"code": "FDS9001", "data": None})
        if request.url.path.endswith("/history"):
            items = [{"refId": 101, "amount": 500000,
                      "transferredAt": "2026-11-03T12:55:00+09:00",
                      "recipientAccountMasked": "***-**-1234"}]
            if self.empty:
                items = []
            elif self.unmasked_history:
                items[0]["recipientAccountMasked"] = "123456789012"
            if items and self.invalid_history_time:
                items[0]["transferredAt"] = "not-a-time"
            if self.two:
                items.append({**items[0], "refId": 102})
            if self.nonconsecutive_repeat:
                items.extend([
                    {**items[0], "refId": 102, "amount": 200000,
                     "transferredAt": "2026-11-03T12:56:00+09:00"},
                    {**items[0], "refId": 103,
                     "transferredAt": "2026-11-03T12:57:00+09:00"},
                ])
            data = {"transferHoldId": self.history_hold_id,
                    "items": items, "hasMore": self.has_more}
            if self.history_extra:
                data["unexpected"] = "value"
            if self.history_missing:
                data.pop("hasMore")
            if self.history_bad_type:
                data["hasMore"] = "false"
        elif request.url.path.endswith("/recipient-context"):
            data = {"transferHoldId": self.recipient_hold_id,
                    "hasSucceededBeforeWindow": False,
                    "firstSucceededAt": ("not-a-time" if self.invalid_recipient_time
                                         else "2026-11-03T12:55:00+09:00"),
                    "otherWithdrawalAccountCount": 1}
        elif request.url.path.endswith("/report"):
            assert request.headers["Idempotency-Key"] == "inv-123"
            self.idempotency_keys.append(request.headers["Idempotency-Key"])
            self.report = json.loads(request.content)
            if self.report_error:
                return httpx.Response(500, json={"code": "FDS9001", "data": None})
            if self.report_status is not None:
                return httpx.Response(self.report_status,
                    json={"code": "FDS9001", "data": None})
            if self.report_non_json:
                return httpx.Response(200, text="not-json")
            if self.report_bad_envelope:
                return httpx.Response(200, json={"code": "0000", "data": []})
            data = {"investigationId": self.ack_id, "status": self.ack_status}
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
    def test_behavior_summary_matches_be_contract(self):
        self.assertEqual(set(BehaviorSummary.model_fields), {
            "backCount", "amountRevisionCount", "confirmActiveSeconds",
            "behaviorScoreStatus", "behaviorRiskScore", "modelVersion", "featureVersion",
        })

    def post(self, app, body=JOB, token=INCOMING):
        return app.post(INVESTIGATION_PATH, headers={"Authorization": f"Bearer {token}"}, json=body)

    @staticmethod
    def report(**changes):
        values = {
            "transferHoldId": 123,
            "attemptNo": 1,
            "status": "COMPLETED",
            "secondaryFindings": [],
            "missingInformation": [],
            "recommendedAction": "MANUAL_CUSTOMER_CONFIRMATION",
            "suggestedQuestions": [],
            "summary": "추가 발견 없음",
        }
        values.update(changes)
        return Report.model_validate(values)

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
        self.assertEqual(backend.queries[:2], [{"attemptNo": "1"}, {"attemptNo": "1"}])
        self.assertTrue(backend.paths[1].endswith("recipient-context"))
        findings = backend.report["secondaryFindings"]
        self.assertEqual(findings[0]["code"], "REGULAR_SPLIT_AMOUNTS")
        self.assertEqual(findings[0]["evidenceTransferIds"], [101, 102])
        self.assertEqual(findings[1]["code"], "MULTIPLE_SOURCE_ACCOUNTS")
        self.assertEqual(findings[1]["evidenceTransferIds"], [])
        self.assertTrue(any("집계만 조회" in item for item in backend.report["missingInformation"]))
        self.assertLessEqual(len(json.dumps(backend.report, ensure_ascii=False).encode()), 16384)
        self.assertNotIn("policyEvidence", backend.report)
        self.assertEqual(backend.report["attemptNo"], 1)

    def test_agent_accepts_back_count_policy_boundaries(self):
        for back_count in (1, 2):
            with self.subTest(back_count=back_count):
                backend = MockBackend()
                body = {**JOB, "behaviorSummary": {
                    **JOB["behaviorSummary"], "backCount": back_count,
                }}
                response = self.post(client(backend), body)
                self.assertEqual(response.status_code, 200)
                self.assertIsNotNone(backend.report)

    def test_attempt_number_is_forwarded_for_all_valid_attempts(self):
        for attempt_no in (1, 2, 3):
            with self.subTest(attempt_no=attempt_no):
                backend = MockBackend(two=True)
                response = self.post(client(backend), {**JOB, "attemptNo": attempt_no})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(backend.queries[:2], [
                    {"attemptNo": str(attempt_no)}, {"attemptNo": str(attempt_no)}
                ])
                self.assertEqual(backend.report["attemptNo"], attempt_no)

    def test_nonconsecutive_equal_amounts_are_not_reported_as_regular_split(self):
        backend = MockBackend(nonconsecutive_repeat=True)
        response = self.post(client(backend))
        self.assertEqual(response.status_code, 200)
        codes = [finding["code"] for finding in backend.report["secondaryFindings"]]
        self.assertNotIn("REGULAR_SPLIT_AMOUNTS", codes)

    def test_empty_or_truncated_history_uses_second_tool(self):
        for backend in (MockBackend(empty=True), MockBackend(has_more=True)):
            with self.subTest(empty=backend.empty, has_more=backend.has_more):
                response = self.post(client(backend))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(backend.paths), 3)
                self.assertTrue(backend.paths[1].endswith("recipient-context"))

    def test_authentication_and_bad_input(self):
        backend = MockBackend()
        app = client(backend)
        self.assertEqual(self.post(app, token=SCORE).status_code, 401)
        self.assertEqual(app.post(INVESTIGATION_PATH, json=JOB).status_code, 401)
        self.assertEqual(self.post(app, {**JOB, "transferHoldId": 0}).status_code, 400)
        invalid_attempts = (None, 0, -1, 4, "1", 1.5, True)
        for attempt_no in invalid_attempts:
            body = {**JOB, "attemptNo": attempt_no}
            if attempt_no is None:
                body.pop("attemptNo")
            self.assertEqual(self.post(app, body).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "123456789"}}).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "123456789*"}}).status_code, 400)
        self.assertEqual(self.post(app, {**JOB, "transferSummary":
            {"amount": 500000, "recipientAccountMasked": "****12345"}}).status_code, 400)
        self.assertEqual(backend.paths, [])
        # Existing score route still has its separate token.
        self.assertEqual(app.post(PATH, headers={"Authorization": f"Bearer {INCOMING}"}, json={}).status_code, 401)

    def test_tokens_must_be_separate(self):
        backend = MockBackend()
        app = create_app(service_token=SCORE, investigation_token=INCOMING,
            agent_token=INCOMING, be_base_url="http://be.test",
            agent_transport=httpx.MockTransport(backend))
        self.assertEqual(self.post(TestClient(app)).status_code, 503)
        self.assertEqual(backend.paths, [])

    def test_unmasked_tool_response_is_rejected(self):
        backend = MockBackend(unmasked_history=True)
        self.assertEqual(self.post(client(backend)).status_code, 502)
        self.assertIsNone(backend.report)

    def test_invalid_tool_timestamps_are_rejected(self):
        for backend in (
            MockBackend(invalid_history_time=True),
            MockBackend(two=True, invalid_recipient_time=True),
        ):
            with self.subTest(recipient=backend.invalid_recipient_time):
                self.assertEqual(self.post(client(backend)).status_code, 502)
                self.assertIsNone(backend.report)

    def test_tool_transport_envelope_and_schema_failures_are_safe(self):
        cases = (
            MockBackend(tool_status=400),
            MockBackend(tool_status=500),
            MockBackend(connect_error=True),
            MockBackend(non_json=True),
            MockBackend(bad_envelope=True),
            MockBackend(history_extra=True),
            MockBackend(history_missing=True),
            MockBackend(history_bad_type=True),
            MockBackend(history_hold_id=999),
            MockBackend(two=True, recipient_hold_id=999),
        )
        for backend in cases:
            with self.subTest(backend=vars(backend)):
                response = self.post(client(backend))
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json()["code"], "INVESTIGATION_FAILED")
                rendered = response.text
                self.assertNotIn(INCOMING, rendered)
                self.assertNotIn(OUTGOING, rendered)
                self.assertNotIn("123456789012", rendered)
                self.assertIsNone(backend.report)

    def test_tool_error_and_report_failure(self):
        backend = MockBackend(tool_error=True)
        self.assertEqual(self.post(client(backend)).status_code, 502)
        self.assertIsNone(backend.report)
        backend = MockBackend(report_error=True)
        self.assertEqual(self.post(client(backend)).status_code, 502)
        self.assertEqual(backend.report["status"], "COMPLETED")

    def test_report_acknowledgement_must_match(self):
        for backend in (
            MockBackend(ack_id="other-investigation"),
            MockBackend(ack_status="FAILED"),
        ):
            with self.subTest(ack_id=backend.ack_id, status=backend.ack_status):
                response = self.post(client(backend))
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json()["code"], "INVESTIGATION_FAILED")

    def test_report_submission_timeout_is_not_completed(self):
        backend = MockBackend(report_slow=True)
        response = self.post(client(backend, tool_timeout=0.01))
        self.assertEqual(response.status_code, 502)
        self.assertIsNone(response.json()["data"])
        self.assertIsNone(backend.report)

    def test_report_transport_and_envelope_failures_are_not_completed(self):
        for backend in (
            MockBackend(report_status=400),
            MockBackend(report_status=500),
            MockBackend(report_connect_error=True),
            MockBackend(report_non_json=True),
            MockBackend(report_bad_envelope=True),
        ):
            with self.subTest(backend=vars(backend)):
                response = self.post(client(backend))
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json()["code"], "INVESTIGATION_FAILED")
                self.assertIsNone(response.json()["data"])

    def test_duplicate_request_reuses_idempotency_key(self):
        backend = MockBackend()
        app = client(backend)
        first = self.post(app)
        second = self.post(app)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(backend.idempotency_keys, ["inv-123", "inv-123"])

    def test_report_attempt_mismatch_is_rejected_before_submission(self):
        async def exercise() -> None:
            backend = MockBackend()
            async with httpx.AsyncClient(transport=httpx.MockTransport(backend)) as http:
                tools = ServerTools("http://be.test", OUTGOING, http)
                job = AgentInput.model_validate(JOB)
                with self.assertRaises(ReportFailure):
                    await tools.submit(job, self.report(attemptNo=2))
            self.assertEqual(backend.paths, [])

        asyncio.run(exercise())

    def test_internal_call_budget_rejects_a_fourth_call(self):
        async def exercise() -> None:
            backend = MockBackend()
            async with httpx.AsyncClient(transport=httpx.MockTransport(backend)) as http:
                tools = ServerTools("http://be.test", OUTGOING, http)
                await tools.history(123, 1)
                await tools.history(123, 1)
                await tools.history(123, 1)
                with self.assertRaises(ToolBudgetFailure):
                    await tools.history(123, 1)
            self.assertEqual(len(backend.paths), 3)

        asyncio.run(exercise())

    def test_internal_tool_failure_types_are_distinct(self):
        async def exercise(backend, expected, *, timeout=5.0) -> None:
            backend.expected_tool_timeout = timeout
            async with httpx.AsyncClient(transport=httpx.MockTransport(backend)) as http:
                tools = ServerTools("http://be.test", OUTGOING, http,
                                    timeout_seconds=timeout)
                with self.assertRaises(expected):
                    await tools.history(123, 1)

        cases = (
            (MockBackend(slow=True), ToolTimeoutFailure, 0.01),
            (MockBackend(connect_error=True), ToolConnectionFailure, 5.0),
            (MockBackend(tool_status=500), ToolHttpFailure, 5.0),
            (MockBackend(non_json=True), ToolResponseFailure, 5.0),
            (MockBackend(bad_envelope=True), ToolResponseFailure, 5.0),
            (MockBackend(history_bad_type=True), ToolResponseFailure, 5.0),
        )
        for backend, expected, timeout in cases:
            with self.subTest(expected=expected.__name__):
                asyncio.run(exercise(backend, expected, timeout=timeout))

    def test_failure_response_and_logs_do_not_expose_sensitive_values(self):
        sensitive = f"{INCOMING} {OUTGOING} 123456789012 full-request-body"

        async def failing_backend(request):
            raise httpx.ConnectError(sensitive, request=request)

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        previous_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            app = create_app(service_token=SCORE, investigation_token=INCOMING,
                agent_token=OUTGOING, be_base_url="http://be.test",
                agent_transport=httpx.MockTransport(failing_backend))
            response = self.post(TestClient(app))
        finally:
            root.removeHandler(handler)
            root.setLevel(previous_level)
            handler.close()

        self.assertEqual(response.status_code, 502)
        observed = response.text + stream.getvalue()
        for value in (INCOMING, OUTGOING, "123456789012", "full-request-body"):
            self.assertNotIn(value, observed)

    def test_report_schema_limits_and_confidence(self):
        for confidence in ("OBSERVED", "INFERRED"):
            finding = Finding(code="REGULAR_SPLIT_AMOUNTS", description="반복",
                evidenceTransferIds=[101], confidence=confidence)
            self.assertEqual(finding.confidence, confidence)
        boundary = Finding(code="REGULAR_SPLIT_AMOUNTS", description="가" * 300,
            evidenceTransferIds=list(range(1, 11)), confidence="OBSERVED")
        self.report(secondaryFindings=[boundary] * 4,
            missingInformation=["가" * 100] * 5,
            suggestedQuestions=["가" * 200] * 3, summary="가" * 500)
        with self.assertRaises(ValidationError):
            Finding(code="REGULAR_SPLIT_AMOUNTS", description="반복",
                evidenceTransferIds=[101], confidence="CERTAIN")
        with self.assertRaises(ValidationError):
            Finding(code="REGULAR_SPLIT_AMOUNTS", description="반복",
                evidenceTransferIds=[0], confidence="OBSERVED")
        with self.assertRaises(ValidationError):
            Finding(code="REGULAR_SPLIT_AMOUNTS", description="가" * 301,
                evidenceTransferIds=[101], confidence="OBSERVED")
        with self.assertRaises(ValidationError):
            Finding(code="REGULAR_SPLIT_AMOUNTS", description="반복",
                evidenceTransferIds=list(range(1, 12)), confidence="OBSERVED")
        with self.assertRaises(ValidationError):
            self.report(secondaryFindings=[boundary] * 5)
        with self.assertRaises(ValidationError):
            self.report(missingInformation=["누락"] * 6)
        with self.assertRaises(ValidationError):
            self.report(suggestedQuestions=["질문"] * 4)
        with self.assertRaises(ValidationError):
            self.report(summary="가" * 501)
        with self.assertRaises(ValidationError):
            self.report(missingInformation=["가" * 101])
        with self.assertRaises(ValidationError):
            self.report(suggestedQuestions=["가" * 201])

    def test_report_evidence_and_total_size_are_validated(self):
        history = HistoryData.model_validate({"transferHoldId": 123, "hasMore": False,
            "items": [{"refId": 101, "amount": 500000,
                "transferredAt": "2026-11-03T12:55:00+09:00",
                "recipientAccountMasked": "***-**-1234"}]})
        known = Finding(code="REGULAR_SPLIT_AMOUNTS", description="반복",
            evidenceTransferIds=[101], confidence="OBSERVED")
        job = AgentInput.model_validate(JOB)
        validate_report(self.report(secondaryFindings=[known]), history, job)
        with self.assertRaises(ReportFailure):
            validate_report(self.report(transferHoldId=999), history, job)
        with self.assertRaises(ReportFailure):
            validate_report(self.report(attemptNo=2), history, job)
        unknown = known.model_copy(update={"evidenceTransferIds": [999]})
        with self.assertRaises(ReportFailure):
            validate_report(self.report(secondaryFindings=[unknown]), history, job)
        oversized = self.report().model_copy(update={"summary": "가" * 6000})
        with self.assertRaises(ReportFailure):
            validate_report(oversized, history, job)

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
