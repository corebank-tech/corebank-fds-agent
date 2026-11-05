"""Compare the frozen twelve-prototype model with challenge-case training on new shared events."""

# 기존 난도 사건을 학습에 편입하고 새 공통 평가셋에서만 두 모델을 비교한다.

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
import tracemalloc
import uuid
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from fds_agent import scale_50k, synthetic, train

PACKAGE = Path(__file__).resolve().parent
CONFIG = PACKAGE / "challenge_training_config.json"
OUTPUT = PACKAGE / "data" / "challenge_training_v1"
SOURCE = PACKAGE / "data" / "scale_50k_v1" / "expanded"
CHALLENGE = PACKAGE / "data" / "challenge_v1"
ORDERED_SPLITS = ("train", "validation", "test")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vector(case: dict[str, Any], order: list[str]) -> tuple[int | None, ...]:
    return tuple(case["expectedFeatures"][key] for key in order)


def burst(raw: dict[str, Any]) -> None:
    events = raw["finalBatch"]["events"]
    backs = [i for i, event in enumerate(events) if event["eventType"] == "STEP_BACK"]
    if len(backs) < 2:
        raise ValueError("Burst pair requires at least two returns")
    first_group = [i for i, event in enumerate(events)
                   if event["eventType"] == "AMOUNT_EDITED" and backs[0] < i < backs[1]]
    later = [i for i, event in enumerate(events)
             if event["eventType"] == "AMOUNT_EDITED" and i > backs[1]]
    if not first_group or not later:
        raise ValueError("Expected spread corrections before burst conversion")
    base = synthetic._parse(events[first_group[-1]]["occurredAt"])
    moved = [deepcopy(events[i]) for i in later]
    for i in reversed(later):
        events.pop(i)
    for number, event in enumerate(moved, 1):
        event["occurredAt"] = synthetic._stamp(base + timedelta(milliseconds=250 * number))
        events.insert(first_group[-1] + number, event)
    for number, event in enumerate(events, 1):
        event["seqNo"] = number


def evaluation_case(proto: dict[str, Any], index: int, config: dict[str, Any],
                    fixtures: dict[str, dict[str, Any]], order: list[str]) -> dict[str, Any]:
    case = scale_50k.make_record(proto, index, config["evaluationSeed"], fixtures,
                                 order, config["featureVersion"])
    if proto.get("pairSource"):
        source = {**proto, "id": proto["pairSource"]}
        raw = synthetic._flow(source, config["evaluationSeed"], index)
        flow_id = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                 f"p6-challenge-train:{config['evaluationSeed']}:{proto['id']}:{index}"))
        raw["flowId"] = flow_id
        for event in raw["finalBatch"]["events"]:
            event["flowId"] = flow_id
        if proto.get("editTiming") == "burst_after_first_back":
            burst(raw)
        synthetic._validate_flow(raw)
        case["rawBehavior"] = raw
        case["expectedFeatures"] = synthetic.extract_features(raw, order)
        case["expectedPolicy"] = synthetic.expected_policy(case["expectedFeatures"], case["policyInput"])
    case["sampleId"] = f"p6ct-{proto['id']}-{index:05d}"
    return case


def write_row(writer: Any, case: dict[str, Any], order: list[str]) -> None:
    writer.writerow([
        case["sampleId"], case["rawBehavior"]["flowId"], case["scenarioPrototype"],
        case["scenarioCategory"], case["syntheticSeed"], case["featureVersion"],
        case["behaviorModelLabel"]["value"], case["behaviorModelLabel"]["reason"],
        *("" if case["expectedFeatures"][key] is None else case["expectedFeatures"][key]
          for key in order),
    ])


def source_checks(config: dict[str, Any]) -> None:
    checks = {
        "expandedCases": SOURCE / "data" / "cases.jsonl",
        "challengeCases": CHALLENGE / "cases.jsonl",
        "baselineModel": SOURCE / "model.json",
    }
    for key, path in checks.items():
        if digest(path) != config["sourceSha256"][key]:
            raise ValueError(f"Source hash changed: {key}")
    old = json.loads((SOURCE / "training_config.json").read_text(encoding="utf-8"))
    if old["modelSeed"] != config["modelSeed"] or old["seed"] != config["sourceTrainSeed"]:
        raise ValueError("Source training seed changed")
    if old["modelSha256"] != config["sourceSha256"]["baselineModel"]:
        raise ValueError("Baseline training configuration mismatch")
    expected_params = {**train.BASELINE, "objective": "binary:logistic", "eval_metric": "logloss",
                       "missing": "numpy.nan", "tree_method": "hist", "n_jobs": 1,
                       "subsample": 1, "colsample_bytree": 1}
    if old["modelParams"] != expected_params or old["threshold"] != config["threshold"]:
        raise ValueError("Baseline parameters or threshold differ")


def build_data(config: dict[str, Any], output: Path, order: list[str]) -> dict[str, Any]:
    data = output / "data"
    data.mkdir(parents=True, exist_ok=False)
    fixtures = {name: json.loads((PACKAGE / "fixtures" / filename).read_text(encoding="utf-8"))
                for name, filename in (("C01", "normal_transfer.json"),
                                       ("C05", "repeated_without_hesitation_transfer.json"),
                                       ("C11", "suspicious_behavior_transfer.json"))}
    old_counts = json.loads((PACKAGE / "scale_50k_config.json").read_text(encoding="utf-8"))["expandedTrainCounts"]
    removed = config["removedPerPrototype"]
    if set(removed) != set(old_counts) or sum(removed.values()) != 1000:
        raise ValueError("Invalid 12-prototype reduction")
    keep = {key: old_counts[key] - removed[key] for key in old_counts}
    counts: Counter[str] = Counter()
    labels: dict[str, Counter[int]] = defaultdict(Counter)
    prototypes: dict[str, set[str]] = defaultdict(set)
    flows: set[str] = set()
    samples: set[str] = set()
    seen_old: Counter[str] = Counter()
    tracemalloc.start()
    start = time.perf_counter()
    with (data / "cases.jsonl").open("wb") as events:
        streams = {split: (data / f"features_{split}.csv").open("w", encoding="utf-8", newline="")
                   for split in ORDERED_SPLITS}
        try:
            writers = {split: csv.writer(stream, lineterminator="\n") for split, stream in streams.items()}
            for writer in writers.values():
                writer.writerow([*scale_50k.CSV_META, *order])

            def emit(case: dict[str, Any]) -> None:
                split = case["split"]
                sample = case["sampleId"]
                flow = case["rawBehavior"]["flowId"]
                if sample in samples or flow in flows:
                    raise ValueError(f"Duplicate sample/flow: {sample}")
                if case["featureVersion"] != config["featureVersion"]:
                    raise ValueError(f"Feature version mismatch: {sample}")
                synthetic._validate_flow(case["rawBehavior"])
                if synthetic.extract_features(case["rawBehavior"], order) != case["expectedFeatures"]:
                    raise ValueError(f"Raw event feature mismatch: {sample}")
                samples.add(sample)
                flows.add(flow)
                prototypes[split].add(case["scenarioPrototype"])
                counts[split] += 1
                labels[split][case["behaviorModelLabel"]["value"]] += 1
                events.write(synthetic._json_bytes(case))
                write_row(writers[split], case, order)

            with (SOURCE / "data" / "cases.jsonl").open(encoding="utf-8") as source:
                for line in source:
                    case = json.loads(line)
                    if case["split"] != "train":
                        continue
                    key = case["scenarioPrototype"]
                    if seen_old[key] < keep[key]:
                        emit(case)
                    seen_old[key] += 1
            if dict(seen_old) != old_counts:
                raise ValueError("Original train prototype counts differ")
            challenge_counts: Counter[str] = Counter()
            with (CHALLENGE / "cases.jsonl").open(encoding="utf-8") as source:
                for line in source:
                    case = json.loads(line)
                    if case["split"] != "challenge":
                        raise ValueError("Challenge split changed")
                    case["split"] = "train"
                    challenge_counts[case["scenarioPrototype"]] += 1
                    emit(case)
            if len(challenge_counts) != 8 or set(challenge_counts.values()) != {125}:
                raise ValueError("Challenge prototype counts changed")
            for proto in config["evaluationPrototypes"]:
                for index in range(proto["count"]):
                    emit(evaluation_case(proto, index, config, fixtures, order))
        finally:
            for stream in streams.values():
                stream.close()
    if counts != {"train": 35000, "validation": 5000, "test": 10000}:
        raise ValueError(f"Split counts differ: {counts}")
    if any(labels[split] != {0: counts[split] // 2, 1: counts[split] // 2}
           for split in ORDERED_SPLITS):
        raise ValueError("Split label balance differs")
    if any(prototypes[a] & prototypes[b] for a in ORDERED_SPLITS for b in ORDERED_SPLITS if a != b):
        raise ValueError("Prototype leakage")
    names = ["cases.jsonl", *(f"features_{split}.csv" for split in ORDERED_SPLITS)]
    _, peak = tracemalloc.get_traced_memory()
    result = {"counts": dict(counts), "labelCounts": {key: dict(value) for key, value in labels.items()},
              "prototypes": {key: sorted(value) for key, value in prototypes.items()},
              "originalTrainRetained": keep, "challengeTrainCounts": dict(challenge_counts),
              "generationSeconds": time.perf_counter() - start, "pythonPeakBytes": peak,
              "fileBytes": {name: (data / name).stat().st_size for name in names},
              "fileSha256": {name: digest(data / name) for name in names}}
    scale_50k.write_json(data / "manifest.json", result)
    return result


def conflict_stats(frame: pd.DataFrame, order: list[str]) -> dict[str, Any]:
    grouped = frame.groupby(order, dropna=False)["behaviorLabel"].agg(["count", "nunique"])
    conflicts = grouped[grouped["nunique"] > 1]
    return {"uniqueVectors": int(len(grouped)), "conflictingVectors": int(len(conflicts)),
            "rowsOnConflictingVectors": int(conflicts["count"].sum()),
            "unavoidableErrorsAtLeast": int(sum(
                min(group.value_counts().to_list())
                for _, group in frame.groupby(order, dropna=False)["behaviorLabel"]
                if group.nunique() > 1))}


def evaluate(model: XGBClassifier, frame: pd.DataFrame, features: pd.DataFrame,
             labels: np.ndarray, threshold: float, order: list[str]) -> dict[str, Any]:
    scores = model.predict_proba(features[order])[:, 1]
    vectors = frame[order].apply(pd.to_numeric, errors="raise")
    conflicting = frame.assign(**{key: vectors[key] for key in order}).groupby(
        order, dropna=False)["behaviorLabel"].transform("nunique") > 1
    wrong = (scores >= threshold).astype(int) != labels
    return {"metrics": train.metrics(labels, scores, threshold),
            "byPrototype": train.by_prototype(frame, scores, threshold),
            "featureConflicts": {**conflict_stats(frame, order),
                                 "errorsOnConflictingVectors": int((wrong & conflicting).sum()),
                                 "errorsOutsideConflictingVectors": int((wrong & ~conflicting).sum())}}


def run(config_path: Path = CONFIG, output: Path = OUTPUT) -> dict[str, Any]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    schema = json.loads((PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
    order = schema["modelInputOrder"]
    if schema["featureVersion"] != config["featureVersion"] or len(order) != 5:
        raise ValueError("Feature schema changed")
    source_checks(config)
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    output.mkdir(parents=True)
    manifest = build_data(config, output, order)
    frames = {}
    inputs = {}
    labels = {}
    for split in ("train", "validation"):
        frames[split], inputs[split], labels[split] = train.load_split(output / "data", split, order)
    # 검증 선택 전에는 시험 CSV를 읽거나 점수화하지 않는다.
    baseline = XGBClassifier()
    baseline.load_model(SOURCE / "model.json")
    augmented = train.train_model(train.BASELINE, inputs["train"], labels["train"])
    augmented.save_model(output / "model.json")
    reloaded = XGBClassifier()
    reloaded.load_model(output / "model.json")
    threshold = config["threshold"]
    validation = {
        "baseline": evaluate(baseline, frames["validation"], inputs["validation"], labels["validation"], threshold, order),
        "augmented": evaluate(reloaded, frames["validation"], inputs["validation"], labels["validation"], threshold, order),
    }
    b = validation["baseline"]["metrics"]
    a = validation["augmented"]["metrics"]
    selected = "augmented" if a["falsePositiveRate"] <= b["falsePositiveRate"] and a["f1"] > b["f1"] else "baseline"
    # 시험셋은 검증 선택 규칙의 결과가 확정된 다음에만 읽어 점수화한다.
    frames["test"], inputs["test"], labels["test"] = train.load_split(output / "data", "test", order)
    train.verify_jsonl_csv(output / "data", frames, order)
    testing = {
        "baseline": evaluate(baseline, frames["test"], inputs["test"], labels["test"], threshold, order),
        "augmented": evaluate(reloaded, frames["test"], inputs["test"], labels["test"], threshold, order),
    }
    reload_match = np.array_equal(augmented.predict_proba(inputs["test"]),
                                  reloaded.predict_proba(inputs["test"]))
    if not reload_match:
        raise ValueError("Saved model score mismatch")
    training_config = {"configVersion": config["configVersion"], "configSha256": digest(config_path),
                       "sourceSha256": config["sourceSha256"], "featureVersion": config["featureVersion"],
                       "featureOrder": order, "missing": "JSON null -> CSV empty -> pandas np.nan; XGBoost missing=np.nan",
                       "seeds": {key: config[key] for key in ("evaluationSeed", "sourceTrainSeed", "challengeSeed", "modelSeed")},
                       "threshold": threshold, "modelParams": {**train.BASELINE, "objective": "binary:logistic",
                                                             "eval_metric": "logloss", "tree_method": "hist",
                                                             "subsample": 1, "colsample_bytree": 1, "n_jobs": 1},
                       "trainAllocation": manifest["originalTrainRetained"],
                       "challengeAllocation": manifest["challengeTrainCounts"],
                       "dataHashes": manifest["fileSha256"], "modelSha256": digest(output / "model.json"),
                       "baselineModelSha256": digest(SOURCE / "model.json"), "selected": selected}
    scale_50k.write_json(output / "training_config.json", training_config)
    report = {"scope": "scripted synthetic behavior only; not fraud detection performance or probability",
              "configVersion": config["configVersion"], "selectionRule": "validation FPR <= baseline and F1 > baseline",
              "selected": selected, "validation": validation, "test": testing,
              "trainingFeatureConflicts": conflict_stats(frames["train"], order),
              "challengeOppositeLabelPairRows": 250,
              "modelReloadScoresIdentical": reload_match,
              "sourcesUnchanged": all(digest(path) == config["sourceSha256"][key] for key, path in {
                  "expandedCases": SOURCE / "data" / "cases.jsonl",
                  "challengeCases": CHALLENGE / "cases.jsonl",
                  "baselineModel": SOURCE / "model.json"}.items())}
    scale_50k.write_json(output / "evaluation.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = run(args.config, args.output)
    print(json.dumps({"selected": result["selected"],
                      "validation": {key: value["metrics"] for key, value in result["validation"].items()},
                      "test": {key: value["metrics"] for key, value in result["test"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
