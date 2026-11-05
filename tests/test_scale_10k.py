"""Check the predeclared 10k comparison design without regenerating large data."""

# 대량 재생성 없이 두 실험군의 건수·라벨·원형 배분을 확인한다.

import json
import unittest
from collections import Counter

from fds_agent import scale_10k


class Scale10kDesignTest(unittest.TestCase):
    def test_counts_labels_and_independent_allocations(self):
        config = json.loads(scale_10k.DEFAULT_CONFIG.read_text(encoding="utf-8"))
        arms = scale_10k.specifications(config)
        self.assertEqual({arm: len([p for p in protos if p["split"] == "train"])
                          for arm, protos in arms.items()}, {"baseline": 6, "expanded": 12})
        for protos in arms.values():
            self.assertEqual(Counter({split: sum(p["count"] for p in protos
                                                 if p["split"] == split)
                                      for split in config["splits"]}), config["splits"])
            self.assertEqual(sum(p["count"] for p in protos
                                 if p["split"] == "train" and p["label"] == 0), 4000)
            self.assertEqual(sum(p["count"] for p in protos
                                 if p["split"] == "train" and p["label"] == 1), 4000)
            for left, right in (("train", "validation"), ("train", "test"),
                                ("validation", "test")):
                self.assertFalse({p["id"] for p in protos if p["split"] == left}
                                 & {p["id"] for p in protos if p["split"] == right})
        before = next(p for p in arms["baseline"] if p["id"] == "normal_single_transfer")
        after = next(p for p in arms["expanded"] if p["id"] == "normal_single_transfer")
        self.assertEqual((before["count"], after["count"]), (1334, 667))
        self.assertIsNot(before, after)
        for split in ("validation", "test"):
            self.assertEqual([p for p in arms["baseline"] if p["split"] == split],
                             [p for p in arms["expanded"] if p["split"] == split])


if __name__ == "__main__":
    unittest.main()
