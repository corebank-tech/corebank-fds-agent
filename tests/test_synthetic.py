"""Contract and reproducibility checks for issue #895 synthetic data."""

# 합성 사건의 계약 정합성·경계 계산·분할 누출을 검증한다.

import csv
import hashlib
import json
import tempfile
import unittest
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from fds_agent.synthetic import (
    PACKAGE_DIR,
    expected_policy,
    extract_features,
    generate,
    policy_input,
    visible_seconds,
)


CONFIG = PACKAGE_DIR / "synthetic_config.json"
FIXTURES = PACKAGE_DIR / "fixtures"
POLICY_FIXTURES = FIXTURES / "policy"
SCHEMA = json.loads((PACKAGE_DIR / "feature_schema.json").read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SyntheticDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.first = cls.root / "first"
        cls.manifest = generate(CONFIG, cls.first)
        cls.records = [
            json.loads(line)
            for line in (cls.first / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        ]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_seed_reproduces_every_file_and_fixed_cases(self):
        before = {path.name: digest(path) for path in FIXTURES.glob("*.json")}
        second = self.root / "second"
        other_manifest = generate(CONFIG, second)
        self.assertEqual(self.manifest, other_manifest)
        for name in ("generation_config.json", "cases.jsonl", "features_train.csv",
                     "features_validation.csv", "features_test.csv", "manifest.json"):
            self.assertEqual((self.first / name).read_bytes(), (second / name).read_bytes())
        self.assertEqual(before, {path.name: digest(path) for path in FIXTURES.glob("*.json")})
        self.assertEqual(self.manifest["actualRows"], 300)
        self.assertEqual(self.manifest["splitCounts"], {"test": 100, "train": 120, "validation": 80})
        self.assertEqual(self.manifest["behaviorLabelCounts"], {"0": 160, "1": 140})
        self.assertEqual(
            self.manifest["policyDecisionCounts"],
            {"CONTINUE": 240, "HOLD(A)": 20, "HOLD(B)": 40},
        )
        for filename, expected_hash in self.manifest["outputSha256"].items():
            self.assertEqual(digest(self.first / filename), expected_hash)
        self.assertEqual(len({case["sampleId"] for case in self.records}), 300)
        self.assertEqual(len({case["rawBehavior"]["flowId"] for case in self.records}), 300)
        for record in self.records:
            if record["sourceFixture"] is None:
                continue
            fixed = json.loads((FIXTURES / record["sourceFixture"]).read_text(encoding="utf-8"))
            for generated_key, fixed_key in (
                ("rawBehavior", "rawBehavior"),
                ("expectedFeatures", "expectedFeatures"),
                ("policyInput", "policyInput"),
                ("expectedPolicy", "expectedPolicy"),
            ):
                self.assertEqual(record[generated_key], fixed[fixed_key])
            self.assertEqual(record["caseId"], fixed["caseId"])
            self.assertEqual(
                record["behaviorModelLabel"]["value"], fixed["behaviorModelLabel"]["value"]
            )
            self.assertEqual(
                record["behaviorModelLabel"]["meaning"], fixed["behaviorModelLabel"]["meaning"]
            )
            prototype = next(
                item for item in json.loads(CONFIG.read_text(encoding="utf-8"))["prototypes"]
                if item["id"] == record["scenarioPrototype"]
            )
            self.assertEqual(record["behaviorModelLabel"]["reason"], prototype["reason"])
        self.assertEqual(
            {item["caseId"] for item in self.records if item["sourceFixture"]},
            {"C01", "C05", "C11"},
        )

    def test_events_features_and_policy_are_consistent(self):
        order = SCHEMA["modelInputOrder"]
        for case in self.records:
            with self.subTest(case=case["sampleId"]):
                raw = case["rawBehavior"]
                batch = raw["finalBatch"]
                events = batch["events"]
                receipt = datetime.fromisoformat(raw["serverReceipt"]["finalBatchReceivedAt"])
                self.assertEqual(
                    datetime.fromisoformat(raw["serverReceipt"]["firstReceivedAt"]), receipt
                )
                self.assertLessEqual(len(events), 100)
                self.assertLessEqual(len(json.dumps(batch).encode("utf-8")), 32 * 1024)
                for index, event in enumerate(events, 1):
                    occurred = datetime.fromisoformat(event["occurredAt"])
                    self.assertEqual(event["flowId"], raw["flowId"])
                    self.assertEqual(event["seqNo"], index)
                    self.assertLessEqual(receipt - timedelta(minutes=30), occurred)
                    self.assertLessEqual(occurred, receipt + timedelta(minutes=5))
                self.assertEqual(
                    case["expectedFeatures"], extract_features(raw, order)
                )
                self.assertEqual(
                    case["expectedPolicy"],
                    expected_policy(case["expectedFeatures"], case["policyInput"]),
                )
                self.assertEqual(case["expectedPolicy"]["currentRequestAdditions"], 1)
                self.assertIsNone(case["expectedPolicy"]["endTimeUpperBound"])
                if "confirmVisibilitySegmentsMs" in raw:
                    visits = raw["confirmVisibilitySegmentsMs"]
                    paired = []
                    opened = None
                    for event in events:
                        if event["eventType"] == "CONFIRM_ENTER":
                            opened = datetime.fromisoformat(event["occurredAt"])
                        elif event["eventType"] == "CONFIRM_LEAVE":
                            self.assertIsNotNone(opened)
                            paired.append(
                                int((datetime.fromisoformat(event["occurredAt"]) - opened).total_seconds() * 1000)
                            )
                            opened = None
                    self.assertEqual(
                        paired,
                        [sum(segment["durationMs"] for segment in visit) for visit in visits],
                    )

    def test_split_is_by_prototype_and_labels_are_independent(self):
        splits = defaultdict(set)
        labels = defaultdict(set)
        by_prototype = defaultdict(list)
        for case in self.records:
            splits[case["scenarioPrototype"]].add(case["split"])
            labels[case["split"]].add(case["behaviorModelLabel"]["value"])
            by_prototype[case["scenarioPrototype"]].append(case)
            self.assertTrue(case["behaviorModelLabel"]["reason"])
            self.assertRegex(case["behaviorModelLabel"]["reason"], r"[가-힣]")
            self.assertEqual(case["featureVersion"], SCHEMA["featureVersion"])
            self.assertEqual(case["syntheticSeed"], 895)
        self.assertEqual(len(splits), 15)
        self.assertEqual(
            {case["scenarioCategory"] for case in self.records},
            {"ordinary", "scripted_suspicious", "repeat_no_hesitation"},
        )
        self.assertTrue(all(len(value) == 1 for value in splits.values()))
        self.assertTrue(all(len(value) == 20 for value in by_prototype.values()))
        self.assertTrue(all(value == {0, 1} for value in labels.values()))
        for name, expected_label, expected_decision in (
            ("normal_current_with_prior_hesitation", 0, "HOLD(A)"),
            ("normal_familiar_split_transfer", 0, "HOLD(B)"),
            ("normal_missing_active_seconds", 0, "CONTINUE"),
            ("scripted_missing_active_seconds", 1, "CONTINUE"),
        ):
            for case in by_prototype[name]:
                self.assertEqual(case["behaviorModelLabel"]["value"], expected_label)
                self.assertEqual(case["expectedPolicy"]["decision"], expected_decision)
        late_committed = by_prototype[
            "repeated_transfer_with_manual_reconsideration_and_late_committed_success"
        ][0]
        self.assertEqual(late_committed["expectedPolicy"]["committedSuccessCount"], 2)
        self.assertGreater(
            datetime.fromisoformat(late_committed["policyInput"]["committedSuccesses"][1]["transferredAt"]),
            datetime.fromisoformat(
                late_committed["policyInput"]["currentUnexecutedRequest"]["requestedAt"]
            ),
        )
        for name in ("normal_missing_active_seconds", "scripted_missing_active_seconds"):
            for case in by_prototype[name]:
                self.assertIsNone(case["expectedFeatures"]["confirmActiveSeconds"])
                self.assertNotIn("confirmActiveSeconds", case["rawBehavior"]["finalBatch"])
        self.assertTrue(
            all(
                not case["expectedPolicy"]["hesitationWarning"]
                and case["behaviorModelLabel"]["value"] == 0
                for case in by_prototype["legitimate_amount_correction"]
            )
        )
        self.assertTrue(
            all(
                not case["expectedPolicy"]["hesitationWarning"]
                and case["behaviorModelLabel"]["value"] == 1
                for case in by_prototype["scripted_fast_amount_revisions"]
            )
        )

    def test_visible_boundary_and_missing_csv_encoding(self):
        self.assertEqual(visible_seconds([29_999, 30_000]), 59)
        self.assertEqual(visible_seconds([30_000, 30_000]), 60)
        self.assertEqual(visible_seconds([29_999, 30_001]), 60)
        self.assertEqual(visible_seconds([4_200, 5_800]), 10)
        self.assertEqual(visible_seconds([0, 0]), 0)
        with self.assertRaises(ValueError):
            visible_seconds([-1])
        for intervals, warning in (([29_999, 30_000], False), ([30_000, 30_000], False)):
            features = {
                "backCount": 1, "amountRevisionCount": 0,
                "confirmActiveSeconds": visible_seconds(intervals),
                "recipientConfirmSeconds": 10, "totalFlowSeconds": 80,
            }
            self.assertEqual(
                expected_policy(features, policy_input("single", {}))["hesitationWarning"],
                warning,
            )

        expected_columns = [
            "sampleId", "flowId", "scenarioPrototype", "scenarioCategory", "syntheticSeed",
            "featureVersion", "behaviorLabel", "labelReason", *SCHEMA["modelInputOrder"],
        ]
        cases = {case["sampleId"]: case for case in self.records}
        for split in ("train", "validation", "test"):
            with (self.first / f"features_{split}.csv").open(
                encoding="utf-8", newline=""
            ) as stream:
                reader = csv.DictReader(stream)
                self.assertEqual(reader.fieldnames, expected_columns)
                for row in reader:
                    case = cases[row["sampleId"]]
                    self.assertEqual(row["flowId"], case["rawBehavior"]["flowId"])
                    self.assertEqual(case["split"], split)
                    self.assertEqual(int(row["behaviorLabel"]), case["behaviorModelLabel"]["value"])
                    self.assertEqual(row["labelReason"], case["behaviorModelLabel"]["reason"])
                    self.assertRegex(row["labelReason"], r"[가-힣]")
                    for feature in SCHEMA["modelInputOrder"]:
                        expected = case["expectedFeatures"][feature]
                        self.assertEqual(row[feature], "" if expected is None else str(expected))
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("pandas is optional for generation; install it to verify model input decoding")
        frame = pd.read_csv(
            self.first / "features_test.csv", keep_default_na=False, na_values=[""]
        )
        active = pd.to_numeric(frame["confirmActiveSeconds"], errors="raise")
        missing = frame["scenarioPrototype"].isin(
            ["normal_missing_active_seconds", "scripted_missing_active_seconds"]
        )
        self.assertTrue(active[missing].isna().all())
        self.assertTrue((active[~missing] == active[~missing]).all())
        back = pd.to_numeric(frame["backCount"], errors="raise")
        familiar = frame["scenarioPrototype"] == "normal_familiar_split_transfer"
        self.assertTrue((back[familiar] == 0).all())
        self.assertFalse(back[familiar].isna().any())

    def test_back_count_policy_boundary(self):
        fixture = json.loads(
            (POLICY_FIXTURES / "hesitation_back_count_boundaries.json").read_text(encoding="utf-8")
        )
        self.assertEqual(len(fixture["cases"]), 4)
        for case in fixture["cases"]:
            with self.subTest(case=case["id"]):
                features = dict(case["features"])
                features.update({"recipientConfirmSeconds": 10, "totalFlowSeconds": 80})
                self.assertEqual(
                    expected_policy(features, policy_input("single", {}))["hesitationWarning"],
                    case["hesitationWarning"],
                )


if __name__ == "__main__":
    unittest.main()
