"""Regression checks for the frozen #896 training pipeline."""

# 학습 입력의 순서·결측값과 모델 재현성을 검증한다.

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from xgboost import XGBClassifier

from fds_agent import train


class TrainingTest(unittest.TestCase):
    def test_feature_order_missing_and_source_cases(self):
        schema = json.loads((train.PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
        order = schema["modelInputOrder"]
        frames = {}
        missing = 0
        for split in ("train", "validation", "test"):
            frame, features, labels = train.load_split(train.DEFAULT_DATA, split, order)
            self.assertEqual(features.columns.tolist(), order)
            self.assertTrue(set(labels).issubset({0, 1}))
            missing += int(np.isnan(features.to_numpy()).sum())
            frames[split] = frame
        self.assertEqual(missing, 40)
        train.verify_jsonl_csv(train.DEFAULT_DATA, frames, order)

    def test_repeat_run_and_reloaded_fixture_inference(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            left = train.run(output=Path(first))
            right = train.run(output=Path(second))
            for name in ("baseline_model.json", "model.json", "training_config.json", "evaluation.json"):
                self.assertEqual(train.digest(Path(first) / name), train.digest(Path(second) / name), name)
            self.assertEqual(left, right)
            self.assertEqual(left["selection"]["name"], "baseline")
            model = XGBClassifier()
            model.load_model(Path(first) / "model.json")
            schema = json.loads((train.PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
            cases = train.fixture_scores(model, schema["modelInputOrder"])
            self.assertEqual(cases, left["fixedFixtureInferenceAfterReload"])
            self.assertEqual([(case["behaviorLabel"], case["expectedPolicy"]) for case in cases],
                             [(0, "CONTINUE"), (1, "CONTINUE"), (0, "HOLD(B)")])


if __name__ == "__main__":
    unittest.main()
