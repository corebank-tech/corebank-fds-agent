import time
import unittest

from fastapi.testclient import TestClient

from fds_agent.api import HEALTH_PATH, PATH, create_app
from fds_agent.inference import InferenceFailed, ModelCorrupt, ModelMissing


TOKEN = "test-only-score-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
REQUEST = {
    "transferHoldId": 123,
    "flowId": "3f1c2b7e-8a4d-4f0e-9c1a-2b6d5e7f8a90",
    "featureVersion": "p6-behavior-v1",
    "features": {
        "backCount": 2,
        "amountRevisionCount": 2,
        "confirmActiveSeconds": 71,
        "recipientConfirmSeconds": 15,
        "totalFlowSeconds": 100,
    },
}


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(create_app(service_token=TOKEN))

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        body = response.json()
        self.assertEqual(body["code"], code)
        self.assertEqual(body["data"], None)
        self.assertEqual(set(body), {"code", "message", "data"})
        self.assertNotIn(TOKEN, response.text)

    def test_success_and_nullable_features(self):
        response = self.client.post(PATH, headers=AUTH, json=REQUEST)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["code"], "0000")
        self.assertEqual(body["data"]["transferHoldId"], 123)
        self.assertEqual(body["data"]["flowId"], REQUEST["flowId"])
        self.assertEqual(body["data"]["modelVersion"], "p6-scale-50k-expanded-v1")
        self.assertEqual(body["data"]["featureVersion"], "p6-behavior-v1")
        self.assertTrue(0 <= body["data"]["behaviorRiskScore"] <= 1)
        nullable = {**REQUEST, "features": {**REQUEST["features"],
                    "confirmActiveSeconds": None, "recipientConfirmSeconds": None}}
        self.assertEqual(self.client.post(PATH, headers=AUTH, json=nullable).status_code, 200)
        one_return = {**REQUEST, "features": {**REQUEST["features"], "backCount": 1}}
        self.assertEqual(self.client.post(PATH, headers=AUTH, json=one_return).status_code, 200)

    def test_health_requires_model_and_three_distinct_valid_tokens(self):
        healthy = TestClient(create_app(
            service_token=TOKEN,
            investigation_token="test-only-investigation-token",
            agent_token="test-only-agent-token",
            be_base_url="http://corebank-server:8080",
        ))
        self.assertEqual(healthy.get(HEALTH_PATH).status_code, 200)
        for values in (
            {"investigation_token": TOKEN, "agent_token": "agent", "be_base_url": "http://be"},
            {"investigation_token": "investigation", "agent_token": "agent", "be_base_url": ""},
            {"investigation_token": "investigation\n", "agent_token": "agent", "be_base_url": "http://be"},
            {"investigation_token": "investigation", "agent_token": "   ", "be_base_url": "http://be"},
        ):
            with self.subTest(values=values):
                unavailable = TestClient(create_app(service_token=TOKEN, **values))
                self.assertEqual(unavailable.get(HEALTH_PATH).status_code, 503)

    def test_header_breaking_score_token_is_rejected(self):
        invalid = TestClient(create_app(service_token="score\nsecret"))
        response = invalid.post(PATH, headers=AUTH, json=REQUEST)
        self.assert_error(response, 401, "SCORE_UNAUTHORIZED")

    def test_authentication_precedes_input_validation(self):
        for headers in ({}, {"Authorization": "Bearer wrong"},
                        {"Authorization": TOKEN}, {"Authorization": "Bearer "}):
            with self.subTest(headers=headers):
                self.assert_error(self.client.post(PATH, headers=headers, json={}),
                                  401, "SCORE_UNAUTHORIZED")

    def test_invalid_request_never_returns_422(self):
        invalid = [
            {**REQUEST, "features": {**REQUEST["features"], "backCount": "1"}},
            {**REQUEST, "features": {**REQUEST["features"], "backCount": None}},
            {**REQUEST, "features": {**REQUEST["features"], "totalFlowSeconds": 10**400}},
            {**REQUEST, "features": {**REQUEST["features"], "extra": 1}},
            {**REQUEST, "features": {key: value for key, value in REQUEST["features"].items()
                                     if key != "totalFlowSeconds"}},
            {**REQUEST, "flowId": "no-flow"},
            {**REQUEST, "transferHoldId": True},
            {**REQUEST, "extra": 1},
            {},
        ]
        for body in invalid:
            with self.subTest(body=body):
                self.assert_error(self.client.post(PATH, headers=AUTH, json=body),
                                  400, "SCORE_INVALID_REQUEST")
        self.assert_error(self.client.post(PATH, headers=AUTH, content="{"),
                          400, "SCORE_INVALID_REQUEST")

    def test_version_mismatch(self):
        self.assert_error(self.client.post(PATH, headers=AUTH,
                          json={**REQUEST, "featureVersion": "old"}),
                          409, "SCORE_FEATURE_VERSION_MISMATCH")

    def test_missing_model(self):
        def missing():
            raise ModelMissing("private path")
        client = TestClient(create_app(scorer_factory=missing, service_token=TOKEN))
        self.assert_error(client.post(PATH, headers=AUTH, json=REQUEST),
                          503, "SCORE_MODEL_UNAVAILABLE")
        def corrupt():
            raise ModelCorrupt("private model detail")
        client = TestClient(create_app(scorer_factory=corrupt, service_token=TOKEN))
        self.assert_error(client.post(PATH, headers=AUTH, json=REQUEST),
                          503, "SCORE_MODEL_UNAVAILABLE")

    def test_failure_and_timeout(self):
        class FailingScorer:
            def predict(self, _):
                raise InferenceFailed("private model detail")
        class SlowScorer:
            def predict(self, _):
                time.sleep(0.1)
                return {"unused": True}
        failed = TestClient(create_app(scorer_factory=FailingScorer, service_token=TOKEN))
        self.assert_error(failed.post(PATH, headers=AUTH, json=REQUEST),
                          500, "SCORE_INFERENCE_FAILED")
        slow = TestClient(create_app(scorer_factory=SlowScorer, service_token=TOKEN,
                                     timeout_seconds=0.01))
        self.assert_error(slow.post(PATH, headers=AUTH, json=REQUEST),
                          504, "SCORE_INFERENCE_TIMEOUT")

    def test_swagger_is_available_without_enabling_cors(self):
        schema = self.client.get("/openapi.json")
        self.assertEqual(schema.status_code, 200)
        paths = schema.json()["paths"]
        self.assertIn(PATH, paths)
        self.assertIn("/internal/fds/investigations/run", paths)
        expected_statuses = {
            PATH: {"200", "400", "401", "409", "500", "503", "504"},
            "/internal/fds/investigations/run":
                {"200", "400", "401", "500", "502", "503", "504"},
        }
        for path, statuses in expected_statuses.items():
            operation = paths[path]["post"]
            self.assertIn("requestBody", operation)
            self.assertTrue(operation["requestBody"]["required"])
            self.assertEqual(set(operation["responses"]), statuses)
            self.assertNotIn("422", operation["responses"])
            self.assertTrue(operation["responses"]["200"]["content"]
                            ["application/json"]["schema"])
        score_request = paths[PATH]["post"]["requestBody"]["content"]
        score_request = score_request["application/json"]["schema"]
        self.assertEqual(set(score_request["required"]),
                         {"transferHoldId", "flowId", "featureVersion", "features"})
        self.assertEqual(score_request["properties"]["features"]["properties"]
                         ["backCount"]["maximum"], 100)
        investigation_request = paths["/internal/fds/investigations/run"]["post"]
        investigation_request = investigation_request["requestBody"]["content"]
        investigation_request = investigation_request["application/json"]["schema"]
        self.assertIn("attemptNo", investigation_request["required"])
        self.assertEqual(investigation_request["properties"]["attemptNo"]["minimum"], 1)
        self.assertEqual(investigation_request["properties"]["attemptNo"]["maximum"], 3)
        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("swagger-ui", docs.text.lower())
        self.assertEqual(self.client.get("/redoc").status_code, 404)
        response = self.client.options(PATH, headers={"Origin": "https://example.com",
                                                     "Access-Control-Request-Method": "POST"})
        self.assertNotIn("access-control-allow-origin", response.headers)


if __name__ == "__main__":
    unittest.main()
