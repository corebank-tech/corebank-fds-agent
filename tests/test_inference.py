import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from fds_agent.inference import (
    BehaviorScorer, FeatureVersionMismatch, InvalidRequest, ModelCorrupt,
    ModelMissing, ModelVersionMismatch,
)


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "fds_agent"
CONFIG = json.loads((PACKAGE / "inference_config.json").read_text(encoding="utf-8"))
FLOW = "3f1c2b7e-8a4d-4f0e-9c1a-2b6d5e7f8a90"
FIXED_SCORES = {
    # Recorded from the selected 50k model using the A1 fixture features.
    "C01": 0.008967091329395771,
    "C05": 0.008967091329395771,
    "C11": 0.9911045432090759,
}


def request(features):
    return {"transferHoldId": 123, "flowId": FLOW,
            "featureVersion": "p6-behavior-v1", "features": features}


class InferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scorer = BehaviorScorer()
        cls.model = XGBClassifier()
        cls.model.load_model(PACKAGE / CONFIG["modelPath"])

    def assert_direct_score(self, features):
        expected = [np.nan if features[key] is None else float(features[key])
                    for key in self.scorer.order]
        frame = pd.DataFrame([expected], columns=self.scorer.order, dtype="float64")
        direct = float(self.model.predict_proba(frame)[0, 1])
        actual = self.scorer.predict(request(features))
        self.assertEqual(actual["behaviorRiskScore"], direct)
        self.assertEqual(actual["modelVersion"], CONFIG["modelVersion"])
        self.assertEqual(actual["featureVersion"], CONFIG["featureVersion"])
        return actual["behaviorRiskScore"]

    def test_fixed_cases_and_key_order(self):
        for path in sorted((PACKAGE / "fixtures").glob("*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            features = case["expectedFeatures"]
            self.assertAlmostEqual(self.assert_direct_score(features),
                                   FIXED_SCORES[case["caseId"]], places=7)
            reversed_features = dict(reversed(list(features.items())))
            self.assertEqual(self.scorer.predict(request(features)),
                             self.scorer.predict(request(reversed_features)))

    def test_null_is_nan_and_not_zero(self):
        features = {"backCount": 1, "amountRevisionCount": 2,
                    "confirmActiveSeconds": None, "recipientConfirmSeconds": None,
                    "totalFlowSeconds": 100}
        missing_score = self.assert_direct_score(features)
        zero_score = self.assert_direct_score({**features, "confirmActiveSeconds": 0,
                                               "recipientConfirmSeconds": 0})
        self.assertNotEqual(missing_score, zero_score)

    def test_boundaries(self):
        self.assert_direct_score({"backCount": 100, "amountRevisionCount": 100,
                                  "confirmActiveSeconds": 1800,
                                  "recipientConfirmSeconds": 0, "totalFlowSeconds": 0})
        self.assert_direct_score({"backCount": 0, "amountRevisionCount": 0,
                                  "confirmActiveSeconds": 0,
                                  "recipientConfirmSeconds": 100000,
                                  "totalFlowSeconds": 100000})

    def test_invalid_inputs(self):
        good = {"backCount": 0, "amountRevisionCount": 0,
                "confirmActiveSeconds": None, "recipientConfirmSeconds": None,
                "totalFlowSeconds": 0}
        invalid = [
            {**good, "backCount": None}, {**good, "backCount": True},
            {**good, "backCount": "1"}, {**good, "backCount": 1.0},
            {**good, "backCount": -1}, {**good, "backCount": 101},
            {**good, "amountRevisionCount": 101},
            {**good, "confirmActiveSeconds": 1801},
            {**good, "totalFlowSeconds": None},
            {**good, "recipientConfirmSeconds": 1},
            {**good, "recipientConfirmSeconds": math.inf},
            {**good, "confirmActiveSeconds": math.nan},
            {**good, "totalFlowSeconds": 10**400},
            {**good, "recipientConfirmSeconds": 10**400,
             "totalFlowSeconds": 10**400},
            {**good, "extra": 1},
            {key: value for key, value in good.items() if key != "backCount"},
        ]
        for features in invalid:
            with self.subTest(features=features), self.assertRaises(InvalidRequest):
                self.scorer.predict(request(features))
        for field, value in (("flowId", None), ("flowId", "not-a-flow"),
                             ("transferHoldId", 0), ("transferHoldId", True),
                             ("featureVersion", None)):
            with self.subTest(field=field), self.assertRaises(InvalidRequest):
                self.scorer.predict({**request(good), field: value})
        with self.assertRaises(FeatureVersionMismatch):
            self.scorer.predict({**request(good), "featureVersion": "old"})

    def test_model_artifact_failures(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            config = dict(CONFIG)
            config["modelPath"] = str(PACKAGE / CONFIG["modelPath"])
            config["trainingConfigPath"] = str(PACKAGE / CONFIG["trainingConfigPath"])
            config["featureSchemaPath"] = str(PACKAGE / CONFIG["featureSchemaPath"])
            path = base / "inference.json"

            def load(**updates):
                path.write_text(json.dumps({**config, **updates}), encoding="utf-8")
                return BehaviorScorer(path)

            with self.assertRaises(ModelMissing):
                load(modelPath=str(base / "missing.json"))
            with self.assertRaises(ModelVersionMismatch):
                load(modelSha256="0" * 64)
            with self.assertRaises(ModelVersionMismatch):
                load(featureVersion="old")
            broken = base / "broken.json"
            broken.write_text("not xgboost", encoding="utf-8")
            import hashlib
            training = json.loads((PACKAGE / CONFIG["trainingConfigPath"]).read_text(encoding="utf-8"))
            training["modelSha256"] = hashlib.sha256(broken.read_bytes()).hexdigest()
            training_path = base / "training.json"
            training_path.write_text(json.dumps(training), encoding="utf-8")
            with self.assertRaises(ModelCorrupt):
                load(modelPath=str(broken), modelSha256=hashlib.sha256(broken.read_bytes()).hexdigest(),
                     trainingConfigPath=str(training_path))


if __name__ == "__main__":
    unittest.main()
