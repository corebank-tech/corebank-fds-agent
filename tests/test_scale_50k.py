"""Validate the frozen 50k experiment design without regenerating 100k cases."""

# 두 모델의 건수·라벨 균형·공통 평가 원형을 사전 설정으로 확인한다.

import json
import unittest

from fds_agent import scale_50k


class Scale50kDesignTest(unittest.TestCase):
    def test_split_counts_balance_and_shared_holdout(self):
        config = json.loads(scale_50k.DEFAULT_CONFIG.read_text(encoding="utf-8"))
        arms = scale_50k.specifications(config)
        self.assertEqual(config["splits"], {"train": 35000, "validation": 5000, "test": 10000})
        self.assertEqual({arm: sum(p["split"] == "train" for p in protos)
                          for arm, protos in arms.items()}, {"baseline": 6, "expanded": 12})
        old = json.loads((scale_50k.PACKAGE / "scale_10k_config.json").read_text(encoding="utf-8"))
        old_eval_ids = {p["id"] for p in old["evaluationPrototypes"]}
        for protos in arms.values():
            self.assertEqual({split: sum(p["count"] for p in protos if p["split"] == split)
                              for split in config["splits"]}, config["splits"])
            for split, half in (("train", 17500), ("validation", 2500), ("test", 5000)):
                self.assertEqual(sum(p["count"] for p in protos
                                     if p["split"] == split and p["label"] == 0), half)
                self.assertEqual(sum(p["count"] for p in protos
                                     if p["split"] == split and p["label"] == 1), half)
            for split in ("validation", "test"):
                self.assertFalse({p["id"] for p in protos if p["split"] == split} & old_eval_ids)
            ids = [p["id"] for p in protos]
            self.assertEqual(len(ids), len(set(ids)))
        for split in ("validation", "test"):
            self.assertEqual([p for p in arms["baseline"] if p["split"] == split],
                             [p for p in arms["expanded"] if p["split"] == split])


if __name__ == "__main__":
    unittest.main()
