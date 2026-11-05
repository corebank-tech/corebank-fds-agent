"""Check feature-invisible edit order and frozen challenge-training allocation."""

# 새 난도 학습 비교의 사건 순서와 사전 고정 배분을 검증한다.

import json
import unittest
from copy import deepcopy

from fds_agent import challenge_training, synthetic


class ChallengeTrainingTests(unittest.TestCase):
    def test_paired_order_changes_without_changing_five_features(self):
        config = json.loads(challenge_training.CONFIG.read_text(encoding="utf-8"))
        order = json.loads((challenge_training.PACKAGE / "feature_schema.json").read_text(
            encoding="utf-8"))["modelInputOrder"]
        for split in ("validation", "test"):
            pair = [item for item in config["evaluationPrototypes"]
                    if item["split"] == split and item.get("pairSource")]
            self.assertEqual(len(pair), 2)
            source = {**pair[0], "id": pair[0]["pairSource"]}
            spread = synthetic._flow(source, config["evaluationSeed"], 0)
            concentrated = deepcopy(spread)
            challenge_training.burst(concentrated)
            synthetic._validate_flow(concentrated)
            self.assertEqual(synthetic.extract_features(spread, order),
                             synthetic.extract_features(concentrated, order))
            def grouped_edits(raw):
                edits = []
                for event in raw["finalBatch"]["events"]:
                    if event["eventType"] == "STEP_BACK":
                        edits.append(0)
                    elif event["eventType"] == "AMOUNT_EDITED":
                        edits[-1] += 1
                return edits
            self.assertEqual(grouped_edits(concentrated),
                             [pair[0]["behavior"]["revisionCount"]] + [0] *
                             (pair[0]["behavior"]["backCount"] - 1))

    def test_replacement_is_balanced(self):
        config = json.loads(challenge_training.CONFIG.read_text(encoding="utf-8"))
        old = json.loads((challenge_training.PACKAGE / "scale_50k_config.json").read_text(
            encoding="utf-8"))["expandedTrainCounts"]
        self.assertEqual(sum(old.values()), 35000)
        self.assertEqual(sum(config["removedPerPrototype"].values()), 1000)
        self.assertEqual(sum(old[k] - config["removedPerPrototype"][k] for k in old), 34000)
        self.assertEqual(sum(p["count"] for p in config["evaluationPrototypes"]
                             if p["split"] == "validation"), 5000)
        self.assertEqual(sum(p["count"] for p in config["evaluationPrototypes"]
                             if p["split"] == "test"), 10000)


if __name__ == "__main__":
    unittest.main()
