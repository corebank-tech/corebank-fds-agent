"""Check that the challenge pair differs in observable events but not model features."""

# 수정 순서 차이가 현행 다섯 피처에 사라지는 경계를 검증한다.

import json
import unittest

from fds_agent import challenge, synthetic


class ChallengeDesignTest(unittest.TestCase):
    def test_paired_event_order_is_valid_and_feature_identical(self):
        config = json.loads(challenge.DEFAULT_CONFIG.read_text(encoding="utf-8"))
        schema = json.loads((challenge.PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
        first, second = config["prototypes"][:2]
        self.assertEqual({first["label"], second["label"]}, {0, 1})
        for index in (0, 17):
            ordinary = challenge.make_case(first, index, config, {}, schema["modelInputOrder"])
            burst = challenge.make_case(second, index, config, {}, schema["modelInputOrder"])
            self.assertEqual(ordinary["expectedFeatures"], burst["expectedFeatures"])
            self.assertNotEqual(ordinary["rawBehavior"]["flowId"], burst["rawBehavior"]["flowId"])
            self.assertNotEqual(
                [e["eventType"] for e in ordinary["rawBehavior"]["finalBatch"]["events"]],
                [e["eventType"] for e in burst["rawBehavior"]["finalBatch"]["events"]])
            synthetic._validate_flow(ordinary["rawBehavior"])
            synthetic._validate_flow(burst["rawBehavior"])


if __name__ == "__main__":
    unittest.main()
