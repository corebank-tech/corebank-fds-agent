"""Reproducible 50,000-row comparison of six versus twelve training prototypes."""

# 공통 검증·시험 사건으로 5만 건 규모의 원형 6개와 12개를 비교한다.

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
import time
import tracemalloc
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sklearn
import xgboost

from fds_agent import synthetic, train

PACKAGE = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE / "scale_50k_config.json"
DEFAULT_OUTPUT = PACKAGE / "data" / "scale_50k_v1"
ARMS = ("baseline", "expanded")
CSV_META = ("sampleId", "flowId", "scenarioPrototype", "scenarioCategory",
            "syntheticSeed", "featureVersion", "behaviorLabel", "labelReason")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def working_set_peak() -> int | None:
    """Return the current process's peak working set on Windows, if available."""
    if sys.platform != "win32":
        return None
    import ctypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("page_fault_count", ctypes.c_uint32),
                    ("peak_working_set_size", ctypes.c_size_t),
                    ("working_set_size", ctypes.c_size_t),
                    ("quota_peak_paged_pool_usage", ctypes.c_size_t),
                    ("quota_paged_pool_usage", ctypes.c_size_t),
                    ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
                    ("quota_non_paged_pool_usage", ctypes.c_size_t),
                    ("pagefile_usage", ctypes.c_size_t),
                    ("peak_pagefile_usage", ctypes.c_size_t)]

    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = ctypes.c_void_p
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    api = ctypes.windll.psapi.GetProcessMemoryInfo
    api.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_uint32)
    api.restype = ctypes.c_int
    if not api(process(), ctypes.byref(counters), counters.cb):
        return None
    return int(counters.peak_working_set_size)


def specifications(config: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    original = json.loads((PACKAGE / "synthetic_config.json").read_text(encoding="utf-8"))
    improvement = json.loads((PACKAGE / "data_improvement_config.json").read_text(encoding="utf-8"))
    initial = [deepcopy(p) for p in original["prototypes"] if p["split"] == "train"]
    added = [deepcopy(p) for p in improvement["newPrototypes"] if p["split"] == "train"]
    if len(initial) != 6 or len(added) != 6:
        raise ValueError("Expected original six and expanded six prototypes")
    for item in added:
        item.pop("stage")
    evaluation = deepcopy(config["evaluationPrototypes"])
    if len(evaluation) != 12:
        raise ValueError("Expected four validation and eight test prototypes")
    all_ids = [p["id"] for p in initial + added + evaluation]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("Prototype ID overlap")
    specs = {}
    for arm, selected in (("baseline", initial), ("expanded", initial + added)):
        counts = config["originalTrainCounts" if arm == "baseline" else "expandedTrainCounts"]
        if set(counts) != {p["id"] for p in selected}:
            raise ValueError("Training allocation mismatch")
        configured = deepcopy(selected + evaluation)
        for prototype in configured:
            if prototype["split"] == "train":
                prototype["count"] = counts[prototype["id"]]
        actual = Counter()
        labels = Counter()
        for prototype in configured:
            actual[prototype["split"]] += prototype["count"]
            labels[(prototype["split"], prototype["label"])] += prototype["count"]
            if not prototype["reason"] or prototype["label"] not in (0, 1):
                raise ValueError("Invalid prototype label or reason")
        if dict(actual) != config["splits"] or any(
            labels[(split, 0)] != labels[(split, 1)] for split in config["splits"]
        ):
            raise ValueError("Unbalanced or wrong split count")
        specs[arm] = configured
    return specs


def make_record(prototype: dict[str, Any], index: int, seed: int,
                fixtures: dict[str, dict[str, Any]], order: list[str], version: str) -> dict[str, Any]:
    if index == 0 and "fixedFixture" in prototype:
        fixed = fixtures[prototype["policyTemplate"]]
        raw, policy = deepcopy(fixed["rawBehavior"]), deepcopy(fixed["policyInput"])
        label = deepcopy(fixed["behaviorModelLabel"])
        label["reason"] = prototype["reason"]
        case_id, source_fixture = fixed["caseId"], prototype["fixedFixture"]
    else:
        raw = synthetic._flow(prototype, seed, index)
        policy = synthetic.policy_input(prototype["policyTemplate"], fixtures)
        label = {"value": prototype["label"], "meaning": (
            "ordinary scripted behavior" if prototype["label"] == 0
            else "scripted suspicious behavior"), "reason": prototype["reason"]}
        case_id, source_fixture = None, None
    synthetic._validate_flow(raw)
    features = synthetic.extract_features(raw, order)
    expectation = synthetic.expected_policy(features, policy)
    if source_fixture and (features != fixed["expectedFeatures"]
                           or expectation != fixed["expectedPolicy"]
                           or label["value"] != prototype["label"]):
        raise ValueError(f"Fixed fixture changed: {source_fixture}")
    return {
        "sampleId": f"p6scale-{prototype['id']}-{index:05d}", "caseId": case_id,
        "scenarioPrototype": prototype["id"], "scenarioCategory": prototype["category"],
        "split": prototype["split"], "syntheticSeed": seed,
        "featureVersion": version, "sourceFixture": source_fixture,
        "rawBehavior": raw, "expectedFeatures": features,
        "policyInput": policy, "expectedPolicy": expectation,
        "behaviorModelLabel": label,
    }


def generate_arm(config: dict[str, Any], arm: str, prototypes: list[dict[str, Any]],
                 data: Path, order: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    data.mkdir(parents=True, exist_ok=False)
    schema_path = PACKAGE / "feature_schema.json"
    fixture_paths = {
        "C01": PACKAGE / "fixtures" / "normal_transfer.json",
        "C11": PACKAGE / "fixtures" / "suspicious_behavior_transfer.json",
        "C05": PACKAGE / "fixtures" / "repeated_without_hesitation_transfer.json",
    }
    fixtures = {name: json.loads(path.read_text(encoding="utf-8"))
                for name, path in fixture_paths.items()}
    generated_config = {"configVersion": f"{config['configVersion']}-{arm}",
                        "featureVersion": config["featureVersion"], "seed": config["seed"],
                        "targetRows": 50000, "prototypes": prototypes}
    write_json(data / "generation_config.json", generated_config)
    split_counts: Counter[str] = Counter()
    label_counts: Counter[str] = Counter()
    policy_counts: Counter[str] = Counter()
    tic = time.perf_counter()
    tracemalloc.reset_peak()
    with (data / "cases.jsonl").open("wb") as case_stream:
        csv_streams = {split: (data / f"features_{split}.csv").open(
            "w", encoding="utf-8", newline="") for split in config["splits"]}
        try:
            writers = {split: csv.writer(stream, lineterminator="\n")
                       for split, stream in csv_streams.items()}
            for writer in writers.values():
                writer.writerow([*CSV_META, *order])
            for prototype in prototypes:
                split = prototype["split"]
                for index in range(prototype["count"]):
                    record = make_record(prototype, index, config["seed"], fixtures,
                                         order, config["featureVersion"])
                    case_stream.write(synthetic._json_bytes(record))
                    writers[split].writerow([
                        record["sampleId"], record["rawBehavior"]["flowId"],
                        record["scenarioPrototype"], record["scenarioCategory"],
                        record["syntheticSeed"], record["featureVersion"],
                        record["behaviorModelLabel"]["value"],
                        record["behaviorModelLabel"]["reason"],
                        *("" if record["expectedFeatures"][key] is None
                          else record["expectedFeatures"][key] for key in order),
                    ])
                    split_counts[split] += 1
                    label_counts[str(record["behaviorModelLabel"]["value"])] += 1
                    policy_counts[record["expectedPolicy"]["decision"]] += 1
        finally:
            for stream in csv_streams.values():
                stream.close()
    generation_seconds = time.perf_counter() - tic
    _, python_peak = tracemalloc.get_traced_memory()
    file_names = ["generation_config.json", "cases.jsonl",
                  *(f"features_{split}.csv" for split in ("train", "validation", "test"))]
    manifest = {
        "configVersion": generated_config["configVersion"],
        "featureVersion": config["featureVersion"], "seed": config["seed"],
        "targetRows": 50000, "actualRows": sum(split_counts.values()),
        "splitCounts": dict(sorted(split_counts.items())),
        "behaviorLabelCounts": dict(sorted(label_counts.items())),
        "policyDecisionCounts": dict(sorted(policy_counts.items())),
        "prototypeCounts": [{"id": p["id"], "split": p["split"],
                              "category": p["category"], "label": p["label"],
                              "count": p["count"]} for p in prototypes],
        "modelInputOrder": order,
        "configSha256": sha(data / "generation_config.json"),
        "featureSchemaSha256": sha(schema_path),
        "fixedFixtureSha256": {p["fixedFixture"]: sha(PACKAGE / "fixtures" / p["fixedFixture"])
                               for p in prototypes if "fixedFixture" in p},
        "outputSha256": {name: sha(data / name) for name in file_names},
    }
    if manifest["splitCounts"] != config["splits"]:
        raise ValueError("Generated split count mismatch")
    write_json(data / "manifest.json", manifest)
    size = {name: (data / name).stat().st_size for name in [*file_names, "manifest.json"]}
    performance = {"generationSeconds": generation_seconds,
                   "pythonAllocatedPeakBytes": python_peak,
                   "processPeakWorkingSetBytesSinceStart": working_set_peak(),
                   "fileBytes": size, "totalFileBytes": sum(size.values())}
    return manifest, performance


def diversity(frame: pd.DataFrame, order: list[str]) -> dict[str, Any]:
    def stats(group: pd.DataFrame) -> dict[str, Any]:
        count = len(group)
        unique = group[order].drop_duplicates().shape[0]
        return {"rows": count, "uniqueFeatureVectors": int(unique),
                "duplicateRows": int(count - unique),
                "duplicateRate": float((count - unique) / count)}

    return {"overall": stats(frame),
            "byPrototype": {name: stats(group) for name, group in frame.groupby("scenarioPrototype")}}


def evaluate(model: xgboost.XGBClassifier, frame: pd.DataFrame,
             features: pd.DataFrame, labels: np.ndarray, threshold: float) -> dict[str, Any]:
    scores = model.predict_proba(features)[:, 1]
    return {"metrics": train.metrics(labels, scores, threshold),
            "byPrototype": train.by_prototype(frame, scores, threshold),
            "errors": train.misclassified_cases(frame, scores, threshold)}


def run(config_path: Path = DEFAULT_CONFIG, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    config_path, output = config_path.resolve(), output.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    schema = json.loads((PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
    if (config["featureVersion"] != schema["featureVersion"] or
            config["modelSeed"] != train.SEED or config["threshold"] != 0.5 or
            config["splits"] != {"train": 35000, "validation": 5000, "test": 10000}):
        raise ValueError("Predeclared experiment settings differ")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite output: {output}")
    if output.is_relative_to(PACKAGE / "fixtures"):
        raise ValueError("Output must not touch fixed fixtures")
    specs = specifications(config)
    order = schema["modelInputOrder"]
    output.mkdir(parents=True)
    tracemalloc.start()
    prepared: dict[str, dict[str, Any]] = {}
    performance: dict[str, Any] = {}
    for arm in ARMS:
        root = output / arm
        data = root / "data"
        manifest, generation_profile = generate_arm(config, arm, specs[arm], data, order)
        train.check_inputs(data, schema)
        frame_train, x_train, y_train = train.load_split(data, "train", order)
        frame_valid, x_valid, y_valid = train.load_split(data, "validation", order)
        train.verify_split(frame_train, "train", manifest, schema["featureVersion"])
        train.verify_split(frame_valid, "validation", manifest, schema["featureVersion"])
        if (set(frame_train["scenarioPrototype"]) & set(frame_valid["scenarioPrototype"])
                or set(frame_train["flowId"]) & set(frame_valid["flowId"])):
            raise ValueError("Train/validation leakage")
        fit_start = time.perf_counter()
        model = train.train_model(train.BASELINE, x_train, y_train)
        training_seconds = time.perf_counter() - fit_start
        root.mkdir(exist_ok=True)
        model.save_model(root / "model.json")
        reloaded = xgboost.XGBClassifier()
        reloaded.load_model(root / "model.json")
        if not np.array_equal(model.predict_proba(x_valid), reloaded.predict_proba(x_valid)):
            raise ValueError("Reloaded model differs")
        validation = evaluate(reloaded, frame_valid, x_valid, y_valid, config["threshold"])
        prepared[arm] = {"root": root, "data": data, "manifest": manifest,
                         "model": reloaded, "trainFrame": frame_train,
                         "trainX": x_train, "trainY": y_train,
                         "validFrame": frame_valid, "validX": x_valid,
                         "validY": y_valid, "validation": validation}
        performance[arm] = {**generation_profile, "trainingSeconds": training_seconds}

    base = prepared["baseline"]["validation"]["metrics"]
    expanded = prepared["expanded"]["validation"]["metrics"]
    improvement = (expanded["falsePositiveRate"] <= base["falsePositiveRate"]
                   and expanded["f1"] > base["f1"])
    selected = "expanded" if improvement else "baseline"
    # No test CSV is opened for scoring until this choice is fixed.
    for split in ("validation", "test"):
        filename = f"features_{split}.csv"
        if sha(prepared["baseline"]["data"] / filename) != sha(
            prepared["expanded"]["data"] / filename
        ):
            raise ValueError(f"Different {split} comparison rows")

    comparison = {"configVersion": config["configVersion"], "configSha256": sha(config_path),
                  "featureVersion": schema["featureVersion"], "seed": config["seed"],
                  "modelSeed": train.SEED, "threshold": config["threshold"],
                  "selectionRule": "Expanded only if validation FPR <= baseline FPR and F1 > baseline F1",
                  "selected": selected, "improvedOnValidation": improvement,
                  "sameValidationAndTestCsv": True,
                  "limitation": "Authored synthetic behavior labels; repeated variants are correlated and do not represent independent fraud cases.",
                  "arms": {}}
    for arm in ARMS:
        item = prepared[arm]
        frame_test, x_test, y_test = train.load_split(item["data"], "test", order)
        train.verify_split(frame_test, "test", item["manifest"], schema["featureVersion"])
        groups = [item["trainFrame"], item["validFrame"], frame_test]
        for i, left in enumerate(groups):
            for right in groups[i + 1:]:
                if (set(left["scenarioPrototype"]) & set(right["scenarioPrototype"])
                        or set(left["flowId"]) & set(right["flowId"])):
                    raise ValueError("Split leakage")
        train.verify_jsonl_csv(item["data"], {"train": groups[0], "validation": groups[1],
                                                  "test": groups[2]}, order)
        evaluation = {"arm": arm,
                      "train": evaluate(item["model"], groups[0], item["trainX"],
                                        item["trainY"], config["threshold"]),
                      "validation": item["validation"],
                      "test": evaluate(item["model"], frame_test, x_test, y_test,
                                       config["threshold"]),
                      "diversity": {"train": diversity(groups[0], order),
                                    "validation": diversity(groups[1], order),
                                    "test": diversity(groups[2], order)}}
        root = item["root"]
        write_json(root / "training_config.json", {
            "arm": arm, "scaleConfigSha256": sha(config_path),
            "generationConfigSha256": sha(item["data"] / "generation_config.json"),
            "dataManifestSha256": sha(item["data"] / "manifest.json"),
            "modelSha256": sha(root / "model.json"),
            "seed": config["seed"], "modelSeed": train.SEED,
            "splitCounts": item["manifest"]["splitCounts"],
            "prototypeCounts": item["manifest"]["prototypeCounts"],
            "featureVersion": schema["featureVersion"], "featureOrder": order,
            "missing": schema["modelMissingValueEncoding"],
            "modelParams": {**train.BASELINE, "objective": "binary:logistic",
                            "eval_metric": "logloss", "missing": "numpy.nan",
                            "tree_method": "hist", "n_jobs": 1, "subsample": 1,
                            "colsample_bytree": 1}, "threshold": config["threshold"],
            "versions": {"python": platform.python_version(), "numpy": np.__version__,
                         "pandas": pd.__version__, "scikitLearn": sklearn.__version__,
                         "xgboost": xgboost.__version__},
        })
        write_json(root / "evaluation.json", evaluation)
        comparison["arms"][arm] = {"rows": item["manifest"]["splitCounts"],
                                   "validation": evaluation["validation"]["metrics"],
                                   "test": evaluation["test"]["metrics"],
                                   "diversity": {split: evaluation["diversity"][split]["overall"]
                                                 for split in ("train", "validation", "test")},
                                   "modelSha256": sha(root / "model.json"),
                                   "manifestSha256": sha(item["data"] / "manifest.json")}
    write_json(output / "comparison.json", comparison)
    performance["processPeakWorkingSetBytesSinceStart"] = working_set_peak()
    performance["completeOutputBytes"] = sum(
        path.stat().st_size for path in output.rglob("*") if path.is_file()
    )
    performance["note"] = "Timing and memory are environment-dependent; excluded from deterministic hash comparison. Peak working set is process-wide since start."
    write_json(output / "performance.json", performance)
    tracemalloc.stop()
    return comparison


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run(args.config, args.output)
    print(json.dumps({"selected": result["selected"],
                      "validation": {arm: item["validation"] for arm, item in result["arms"].items()},
                      "test": {arm: item["test"] for arm, item in result["arms"].items()}},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
