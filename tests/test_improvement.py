"""Reproduction and isolation checks for the two predeclared data experiments."""

# 데이터 개선 단계가 재현되고 기존 산출물과 분리되는지 확인한다.

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from xgboost import XGBClassifier

from fds_agent import improvement, train


class ImprovementTest(unittest.TestCase):
    def test_stage_design_and_missing_value_conversion(self):
        config = json.loads(improvement.DEFAULT_CONFIG.read_text(encoding="utf-8"))
        specs = {stage: improvement.stage_config(config, stage) for stage in improvement.STAGES}
        self.assertEqual([spec["targetRows"] for spec in specs.values()], [320, 400, 440])
        for spec in specs.values():
            ids = [item["id"] for item in spec["prototypes"]]
            self.assertEqual(len(ids), len(set(ids)))
        original_test, original_features, _ = train.load_split(
            train.DEFAULT_DATA, "test", ["backCount", "amountRevisionCount",
            "confirmActiveSeconds", "recipientConfirmSeconds", "totalFlowSeconds"])
        self.assertEqual(len(original_test), 100)
        self.assertEqual(int(np.isnan(original_features.to_numpy()).sum()), 40)
        self.assertEqual(int((original_features["confirmActiveSeconds"] == 0).sum()), 0)

    def test_two_runs_match_and_old_inputs_are_preserved(self):
        old_paths = [train.DEFAULT_DATA / "manifest.json",
                     train.PACKAGE / "data" / "model" / "evaluation.json",
                     train.PACKAGE / "feature_schema.json",
                     train.PACKAGE / "synthetic_config.json"]
        original_hashes = {str(path): train.digest(path) for path in old_paths}
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            left = improvement.run(output=Path(first))
            right = improvement.run(output=Path(second))
            self.assertEqual(left, right)
            self.assertEqual(left["selectedStage"], "experiment2")
            names = sorted(str(path.relative_to(first)) for path in Path(first).rglob("*") if path.is_file())
            self.assertEqual(names, sorted(str(path.relative_to(second)) for path in Path(second).rglob("*") if path.is_file()))
            for name in names:
                self.assertEqual(train.digest(Path(first) / name), train.digest(Path(second) / name), name)
            for stage in improvement.STAGES:
                model = XGBClassifier()
                model.load_model(Path(first) / stage / "model.json")
                frame, features, labels = train.load_split(Path(first) / stage / "data", "test",
                                                           json.loads((train.PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))["modelInputOrder"])
                self.assertEqual(len(frame), 120)
                actual = train.metrics(labels, model.predict_proba(features)[:, 1], 0.5)
                self.assertEqual(actual, left["stages"][stage]["test"])
        self.assertEqual(original_hashes, {str(path): train.digest(path) for path in old_paths})


if __name__ == "__main__":
    unittest.main()
