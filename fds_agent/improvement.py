"""Run the predeclared two-stage #896 synthetic data experiment."""

# 사전 고정한 두 단계의 학습 원형 추가 실험을 재현한다.

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sklearn
import xgboost

from fds_agent import synthetic, train

PACKAGE = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE / "data_improvement_config.json"
DEFAULT_OUTPUT = PACKAGE / "data" / "improvement_v1"
STAGES = ("baseline", "experiment1", "experiment2")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def stage_config(config: dict[str, Any], stage: str) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    old = json.loads((PACKAGE / "synthetic_config.json").read_text(encoding="utf-8"))
    chosen = deepcopy(old["prototypes"][:10])
    if [p["split"] for p in chosen] != ["train"] * 6 + ["validation"] * 4:
        raise ValueError("Original prototype order or split changed")
    include = {"all"}
    if stage in ("experiment1", "experiment2"):
        include.add("experiment1")
    if stage == "experiment2":
        include.add("experiment2")
    for prototype in config["newPrototypes"]:
        if prototype["stage"] in include:
            copied = deepcopy(prototype)
            del copied["stage"]
            chosen.append(copied)
    ids = [p["id"] for p in chosen]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate prototype ID")
    if any(p["split"] not in ("train", "validation", "test") for p in chosen):
        raise ValueError("Invalid split")
    return {
        "configVersion": f"{config['configVersion']}-{stage}",
        "featureVersion": config["featureVersion"], "seed": config["seed"],
        "samplesPerPrototype": config["samplesPerPrototype"],
        "targetRows": len(chosen) * config["samplesPerPrototype"],
        "countRationale": "사전 고정된 행동 원형당 20개 변형을 생성한다. 통계적 표본 크기 산정은 아니다.",
        "splitRationale": "기준 학습 6원형에 두 단계의 학습 원형만 누적하고 동일한 검증 4원형과 새로운 시험 6원형을 유지한다.",
        "prototypes": chosen,
    }


def _features(data: Path, split: str, order: list[str], manifest: dict[str, Any]):
    frame, x, y = train.load_split(data, split, order)
    train.verify_split(frame, split, manifest, manifest["featureVersion"])
    return frame, x, y


def _evaluate(model, frame, x, y, threshold: float) -> dict[str, Any]:
    scores = model.predict_proba(x)[:, 1]
    return {
        "metrics": train.metrics(y, scores, threshold),
        "byPrototype": train.by_prototype(frame, scores, threshold),
        "errors": train.misclassified_cases(frame, scores, threshold),
    }


def _assert_no_leakage(groups: list[pd.DataFrame]) -> None:
    for i, left in enumerate(groups):
        for right in groups[i + 1:]:
            if set(left["scenarioPrototype"]) & set(right["scenarioPrototype"]):
                raise ValueError("Prototype leakage")
            if set(left["flowId"]) & set(right["flowId"]):
                raise ValueError("Flow leakage")


def run(config_path: Path = DEFAULT_CONFIG, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    config_path = config_path.resolve()
    output = output.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    schema = json.loads((PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
    if config["featureVersion"] != schema["featureVersion"]:
        raise ValueError("Feature version mismatch")
    if config["modelSeed"] != train.SEED or config["threshold"] != 0.5:
        raise ValueError("Predeclared model seed or threshold changed")
    if config["samplesPerPrototype"] != 20:
        raise ValueError("Predeclared prototype count changed")
    if len(config["newPrototypes"]) != 12:
        raise ValueError("Predeclared prototype set changed")
    order = schema["modelInputOrder"]
    baseline_data = PACKAGE / "data" / "synthetic"
    original = train.check_inputs(baseline_data, schema)
    old_config_hash = _sha(PACKAGE / "synthetic_config.json")
    original_model_config_hash = _sha(PACKAGE / "data" / "model" / "training_config.json")

    prepared: dict[str, dict[str, Any]] = {}
    for stage in STAGES:
        root = output / stage
        spec = stage_config(config, stage)
        generated_config = root / "generation_input.json"
        _write(generated_config, spec)
        data = root / "data"
        synthetic.generate(generated_config, data)
        manifest = train.check_inputs(data, schema)
        frame_train, x_train, y_train = _features(data, "train", order, manifest)
        frame_valid, x_valid, y_valid = _features(data, "validation", order, manifest)
        _assert_no_leakage([frame_train, frame_valid])
        model = train.train_model(train.BASELINE, x_train, y_train)
        model_path = root / "model.json"
        model.save_model(model_path)
        loaded = xgboost.XGBClassifier()
        loaded.load_model(model_path)
        if not np.array_equal(model.predict_proba(x_valid), loaded.predict_proba(x_valid)):
            raise ValueError("Model reload mismatch")
        valid = _evaluate(loaded, frame_valid, x_valid, y_valid, config["threshold"])
        _write(root / "training_config.json", {
            "stage": stage, "experimentConfigSha256": _sha(config_path),
            "generationInputSha256": _sha(generated_config),
            "originalSyntheticConfigSha256": old_config_hash,
            "originalModelTrainingConfigSha256": original_model_config_hash,
            "originalSyntheticManifestSha256": _sha(baseline_data / "manifest.json"),
            "generationSeed": config["seed"], "modelSeed": train.SEED,
            "featureVersion": schema["featureVersion"], "featureOrder": order,
            "missing": schema["modelMissingValueEncoding"],
            "modelParams": {**train.BASELINE, "objective": "binary:logistic", "missing": "numpy.nan",
                            "tree_method": "hist", "n_jobs": 1, "subsample": 1,
                            "colsample_bytree": 1, "eval_metric": "logloss"},
            "threshold": config["threshold"], "splitCounts": manifest["splitCounts"],
            "prototypeSplits": manifest["prototypeCounts"],
            "sourceHashes": {"manifest.json": _sha(data / "manifest.json"),
                             **{name: _sha(data / name) for name in manifest["outputSha256"]}},
            "modelSha256": _sha(model_path),
            "versions": {"python": platform.python_version(), "numpy": np.__version__,
                         "pandas": pd.__version__, "scikitLearn": sklearn.__version__,
                         "xgboost": xgboost.__version__},
        })
        prepared[stage] = {"root": root, "data": data, "manifest": manifest,
                           "train": frame_train, "xTrain": x_train, "yTrain": y_train,
                           "validation": frame_valid,
                           "model": loaded, "validationResult": valid}

    # Each stage's validation is the same authored cases, evaluated only with its own fitted model.
    validation_hash = _sha(prepared["baseline"]["data"] / "features_validation.csv")
    test_hash = _sha(prepared["baseline"]["data"] / "features_test.csv")
    for stage in STAGES[1:]:
        if (_sha(prepared[stage]["data"] / "features_validation.csv") != validation_hash
                or _sha(prepared[stage]["data"] / "features_test.csv") != test_hash):
            raise ValueError("Comparison splits differ")
    base = prepared["baseline"]["validationResult"]["metrics"]
    chosen = "baseline"
    for stage in STAGES[1:]:
        result = prepared[stage]["validationResult"]["metrics"]
        current = prepared[chosen]["validationResult"]["metrics"]
        if (result["falsePositiveRate"] <= base["falsePositiveRate"]
                and result["f1"] > base["f1"]
                and (result["f1"] > current["f1"]
                     or (result["f1"] == current["f1"]
                         and result["confusionMatrix"]["fn"] < current["confusionMatrix"]["fn"]))):
            chosen = stage

    # Test CSVs are first parsed after every stage is fitted and the choice is fixed.
    summary = {"issue": "896-followup", "featureVersion": schema["featureVersion"],
               "experimentConfigSha256": _sha(config_path),
               "oldDataManifestSha256": _sha(baseline_data / "manifest.json"),
               "oldModelConfigSha256": original_model_config_hash,
               "originalRows": original["actualRows"],
               "selectionRule": config["selectionRule"], "selectedStage": chosen,
               "testSelectionProhibited": True, "stages": {}}
    frames = []
    for stage in STAGES:
        item = prepared[stage]
        frame_test, x_test, y_test = _features(item["data"], "test", order, item["manifest"])
        _assert_no_leakage([item["train"], item["validation"], frame_test])
        train.verify_jsonl_csv(item["data"], {"train": item["train"],
                                              "validation": item["validation"],
                                              "test": frame_test}, order)
        model = item["model"]
        result = {"stage": stage, "train": _evaluate(model, item["train"],
                   item["xTrain"], item["yTrain"], config["threshold"]),
                  "validation": item["validationResult"],
                  "test": _evaluate(model, frame_test, x_test, y_test, config["threshold"]),
                  "limitation": "Authored synthetic behavior labels; not real fraud detection performance or fraud probability. Twenty variants per prototype are correlated."}
        _write(item["root"] / "evaluation.json", result)
        summary["stages"][stage] = {
            "rows": item["manifest"]["splitCounts"],
            "validation": result["validation"]["metrics"],
            "test": result["test"]["metrics"],
            "modelSha256": _sha(item["root"] / "model.json"),
            "dataManifestSha256": _sha(item["data"] / "manifest.json"),
        }
        frames.append(frame_test)
    if any(not frames[0].equals(frame) for frame in frames[1:]):
        raise ValueError("Final test rows differ across arms")
    _write(output / "comparison.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run(args.config, args.output)
    print(json.dumps({"selectedStage": result["selectedStage"],
                      "stages": {key: {"validation": value["validation"], "test": value["test"]}
                                 for key, value in result["stages"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
