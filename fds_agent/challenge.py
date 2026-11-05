"""Evaluate the frozen 50k expanded model on predeclared behavior challenges."""

# 새 행동 사건만 생성해 저장된 모델의 일반화 한계를 별도로 측정한다.

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import uuid
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import xgboost

from fds_agent import scale_50k, synthetic, train

PACKAGE = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE / "challenge_config.json"
DEFAULT_OUTPUT = PACKAGE / "data" / "challenge_v1"
SOURCE = PACKAGE / "data" / "scale_50k_v1" / "expanded"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vector(values: Any, order: list[str]) -> tuple[int | None, ...]:
    return tuple(None if pd.isna(values[key]) else int(values[key]) for key in order)


def burst_after_first_back(raw: dict[str, Any]) -> None:
    events = raw["finalBatch"]["events"]
    edits = [i for i, event in enumerate(events) if event["eventType"] == "AMOUNT_EDITED"]
    backs = [i for i, event in enumerate(events) if event["eventType"] == "STEP_BACK"]
    if len(edits) != 2 or len(backs) != 2 or not (backs[0] < edits[0] < backs[1] < edits[1]):
        raise ValueError("Unexpected source sequence for paired burst")
    first = events[edits[0]]
    another = deepcopy(first)
    another["occurredAt"] = synthetic._stamp(
        synthetic._parse(first["occurredAt"]) + timedelta(milliseconds=500)
    )
    events.pop(edits[1])
    events.insert(edits[0] + 1, another)
    for number, event in enumerate(events, 1):
        event["seqNo"] = number


def make_case(prototype: dict[str, Any], index: int, config: dict[str, Any],
              fixtures: dict[str, dict[str, Any]], order: list[str]) -> dict[str, Any]:
    setting = {**prototype, "split": "challenge"}
    case = scale_50k.make_record(setting, index, config["seed"], fixtures,
                                 order, config["featureVersion"])
    if "pairSource" in prototype:
        source = {**setting, "id": prototype["pairSource"]}
        raw = synthetic._flow(source, config["seed"], index)
        flow_id = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                 f"p6-challenge:{config['seed']}:{prototype['id']}:{index}"))
        raw["flowId"] = flow_id
        for event in raw["finalBatch"]["events"]:
            event["flowId"] = flow_id
        if prototype.get("editTiming") == "burst_after_first_back":
            burst_after_first_back(raw)
        synthetic._validate_flow(raw)
        features = synthetic.extract_features(raw, order)
        case["rawBehavior"] = raw
        case["expectedFeatures"] = features
        case["expectedPolicy"] = synthetic.expected_policy(features, case["policyInput"])
    case["sampleId"] = f"p6challenge-{prototype['id']}-{index:04d}"
    case["split"] = "challenge"
    return case


def source_sets(order: list[str]) -> tuple[set[str], set[str], dict[tuple[int | None, ...], set[int]]]:
    ids: set[str] = set()
    flows: set[str] = set()
    training: dict[tuple[int | None, ...], set[int]] = defaultdict(set)
    for split in ("train", "validation", "test"):
        frame, _, _ = train.load_split(SOURCE / "data", split, order)
        ids.update(frame["scenarioPrototype"])
        flows.update(frame["flowId"])
        if split == "train":
            for _, row in frame.iterrows():
                training[vector(row, order)].add(int(row["behaviorLabel"]))
    return ids, flows, training


def run(config_path: Path = DEFAULT_CONFIG, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    config_path, output = config_path.resolve(), output.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    schema_path = PACKAGE / "feature_schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    model_path = PACKAGE / config["modelPath"]
    training_path = SOURCE / "training_config.json"
    frozen = json.loads(training_path.read_text(encoding="utf-8"))
    order = schema["modelInputOrder"]
    if (config["featureVersion"] != schema["featureVersion"]
            or order != frozen["featureOrder"]
            or config["threshold"] != frozen["threshold"]
            or config["modelPath"] != "data/scale_50k_v1/expanded/model.json"
            or digest(model_path) != config["modelSha256"] == frozen["modelSha256"]):
        raise ValueError("Frozen model, threshold, or feature contract differs")
    prototypes = config["prototypes"]
    if (len(prototypes) != 8 or config["countPerPrototype"] != 125
            or len({p["id"] for p in prototypes}) != len(prototypes)
            or Counter(p["label"] for p in prototypes) != {0: 4, 1: 4}):
        raise ValueError("Predeclared challenge allocation differs")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite: {output}")
    existing_ids, existing_flows, training = source_sets(order)
    if {p["id"] for p in prototypes} & existing_ids:
        raise ValueError("Prototype reused from frozen experiment")
    fixtures = {name: json.loads((PACKAGE / "fixtures" / filename).read_text(encoding="utf-8"))
                for name, filename in (("C01", "normal_transfer.json"),
                                       ("C11", "suspicious_behavior_transfer.json"),
                                       ("C05", "repeated_without_hesitation_transfer.json"))}
    output.mkdir(parents=True)
    cases: list[dict[str, Any]] = []
    with (output / "cases.jsonl").open("wb") as stream:
        for prototype in prototypes:
            for index in range(config["countPerPrototype"]):
                case = make_case(prototype, index, config, fixtures, order)
                if synthetic.extract_features(case["rawBehavior"], order) != case["expectedFeatures"]:
                    raise ValueError("Raw events and case features differ")
                stream.write(synthetic._json_bytes(case))
                cases.append(case)
    if {case["rawBehavior"]["flowId"] for case in cases} & existing_flows:
        raise ValueError("Flow ID reused from frozen experiment")
    if len({case["rawBehavior"]["flowId"] for case in cases}) != len(cases):
        raise ValueError("Duplicate challenge flow ID")
    paired = defaultdict(dict)
    for case in cases:
        if case["scenarioPrototype"] in {"challenge_spaced_two_returns", "challenge_burst_then_empty_return"}:
            index = int(case["sampleId"].rsplit("-", 1)[1])
            paired[index][case["scenarioPrototype"]] = case
    if len(paired) != 125 or any(
        len(pair) != 2 or len({tuple(item["expectedFeatures"][key] for key in order)
                              for item in pair.values()}) != 1
        for pair in paired.values()
    ):
        raise ValueError("Paired flows do not share exactly five features")
    with (output / "features_challenge.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow([*scale_50k.CSV_META, *order])
        for case in cases:
            writer.writerow([case["sampleId"], case["rawBehavior"]["flowId"],
                             case["scenarioPrototype"], case["scenarioCategory"],
                             case["syntheticSeed"], case["featureVersion"],
                             case["behaviorModelLabel"]["value"],
                             case["behaviorModelLabel"]["reason"],
                             *("" if case["expectedFeatures"][key] is None
                               else case["expectedFeatures"][key] for key in order)])
    frame, features, labels = train.load_split(output, "challenge", order)
    train.verify_jsonl_csv(output, {"challenge": frame}, order)
    if not np.isnan(features["confirmActiveSeconds"]).sum() == 250:
        raise ValueError("Challenge missing-value conversion differs")
    model = xgboost.XGBClassifier()
    model.load_model(model_path)
    scores = model.predict_proba(features)[:, 1]
    threshold = config["threshold"]
    predictions = (scores >= threshold).astype(int)
    with (output / "predictions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["sampleId", "scenarioPrototype", "behaviorLabel", "score", "prediction"])
        for index, row in frame.iterrows():
            writer.writerow([row["sampleId"], row["scenarioPrototype"], int(labels[index]),
                             float(scores[index]), int(predictions[index])])
    vectors = [vector(row, order) for _, row in frame.iterrows()]
    by_vector: dict[tuple[int | None, ...], set[int]] = defaultdict(set)
    for key, label in zip(vectors, labels):
        by_vector[key].add(int(label))
    conflict = {key for key, values in by_vector.items() if len(values) > 1}
    by_prototype = []
    for prototype in prototypes:
        indices = frame.index[frame["scenarioPrototype"] == prototype["id"]].tolist()
        values = [float(scores[index]) for index in indices]
        errors = [index for index in indices if predictions[index] != labels[index]]
        by_prototype.append({"prototype": prototype["id"], "label": prototype["label"],
                             "count": len(indices), "fp": int(sum(labels[i] == 0 for i in errors)),
                             "fn": int(sum(labels[i] == 1 for i in errors)),
                             "score": {"min": min(values), "median": statistics.median(values),
                                       "mean": statistics.mean(values), "max": max(values)},
                             "featureLimitedErrors": sum(vectors[i] in conflict for i in errors),
                             "misclassifiedSamples": [frame.iloc[i]["sampleId"] for i in errors]})
    unique = len(by_vector)
    overlap_indices = [i for i, key in enumerate(vectors) if key in training]
    mismatch = [i for i, key in enumerate(vectors) if predictions[i] != labels[i]]
    result = {"scope": "Additional synthetic behavior challenge; not actual fraud performance",
              "modelSha256": config["modelSha256"], "modelReloaded": True,
              "threshold": threshold, "featureVersion": schema["featureVersion"],
              "featureOrder": order, "seed": config["seed"],
              "metrics": train.metrics(labels, scores, threshold),
              "byPrototype": by_prototype,
              "diversity": {"rows": len(frame), "uniqueFeatureVectors": unique,
                            "duplicateRows": len(frame) - unique,
                            "duplicateRate": (len(frame) - unique) / len(frame),
                            "rowsWithTrainingVector": len(overlap_indices),
                            "uniqueVectorsInTraining": len({vectors[i] for i in overlap_indices}),
                            "rowsWithOppositeTrainingLabel": sum(
                                int(labels[i]) not in training[vectors[i]] for i in overlap_indices)},
              "featureLimit": {"conflictingFeatureVectors": len(conflict),
                               "rowsOnConflictingVectors": sum(key in conflict for key in vectors),
                               "errorsOnConflictingVectors": sum(vectors[i] in conflict for i in mismatch),
                               "otherErrors": sum(vectors[i] not in conflict for i in mismatch),
                               "pairedEventsDiffer": all(
                                   [event["eventType"] for event in pair["challenge_spaced_two_returns"]["rawBehavior"]["finalBatch"]["events"]]
                                   != [event["eventType"] for event in pair["challenge_burst_then_empty_return"]["rawBehavior"]["finalBatch"]["events"]]
                                   for pair in paired.values())}}
    manifest = {"configVersion": config["configVersion"], "configSha256": digest(config_path),
                "featureSchemaSha256": digest(schema_path), "modelSha256": digest(model_path),
                "trainingConfigSha256": digest(training_path), "seed": config["seed"],
                "count": len(cases), "labelCounts": dict(sorted(Counter(map(str, labels)).items())),
                "prototypeCounts": {p["id"]: config["countPerPrototype"] for p in prototypes},
                "outputSha256": {name: digest(output / name) for name in
                                 ("cases.jsonl", "features_challenge.csv", "predictions.csv")}}
    scale_50k.write_json(output / "manifest.json", manifest)
    result["manifestSha256"] = digest(output / "manifest.json")
    scale_50k.write_json(output / "evaluation.json", result)
    if digest(model_path) != config["modelSha256"]:
        raise ValueError("Frozen model changed during evaluation")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run(args.config, args.output)
    print(json.dumps({"metrics": result["metrics"], "diversity": result["diversity"],
                      "featureLimit": result["featureLimit"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
