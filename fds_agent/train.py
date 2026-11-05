"""Reproducible #896 XGBoost training on the frozen #895 synthetic split."""

# 고정된 피처 순서와 데이터 분할로 행동 모델을 학습·평가한다.

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import platform
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.metrics import average_precision_score, confusion_matrix, precision_score, recall_score, f1_score
from xgboost import XGBClassifier

PACKAGE = Path(__file__).resolve().parent
DEFAULT_DATA = PACKAGE / "data" / "synthetic"
DEFAULT_OUTPUT = PACKAGE / "data" / "model"
SEED = 896
THRESHOLDS = (0.3, 0.4, 0.5, 0.6, 0.7)
BASELINE = {
    "max_depth": 2, "min_child_weight": 1, "reg_lambda": 1,
    "learning_rate": 0.1, "n_estimators": 40,
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def check_inputs(data: Path, schema: dict[str, Any]) -> dict[str, Any]:
    manifest = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    config = json.loads((data / "generation_config.json").read_text(encoding="utf-8"))
    order = schema["modelInputOrder"]
    if manifest["featureVersion"] != schema["featureVersion"] or config["featureVersion"] != schema["featureVersion"]:
        raise ValueError("Feature version mismatch")
    if manifest["modelInputOrder"] != order or [f["name"] for f in schema["features"]] != order:
        raise ValueError("Feature order mismatch")
    if manifest["seed"] != config["seed"] or manifest["actualRows"] != config["targetRows"]:
        raise ValueError("Generation configuration mismatch")
    if manifest["configSha256"] != digest(data / "generation_config.json"):
        raise ValueError("Generation config hash mismatch")
    if manifest["featureSchemaSha256"] != digest(PACKAGE / "feature_schema.json"):
        raise ValueError("Feature schema hash mismatch")
    for name, expected in manifest["outputSha256"].items():
        if digest(data / name) != expected:
            raise ValueError(f"Input hash mismatch: {name}")
    for name, expected in manifest["fixedFixtureSha256"].items():
        if digest(PACKAGE / "fixtures" / name) != expected:
            raise ValueError(f"Fixed fixture hash mismatch: {name}")
    expected_splits = {item["id"]: item["split"] for item in config["prototypes"]}
    if len(expected_splits) != len(config["prototypes"]):
        raise ValueError("Duplicate prototype")
    manifest_splits = {item["id"]: item["split"] for item in manifest["prototypeCounts"]}
    if expected_splits != manifest_splits:
        raise ValueError("Prototype split mismatch")
    return manifest


def load_split(data: Path, split: str, order: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    path = data / f"features_{split}.csv"
    frame = pd.read_csv(path, encoding="utf-8", keep_default_na=False, na_values=[""])
    expected = ["sampleId", "flowId", "scenarioPrototype", "scenarioCategory", "syntheticSeed",
                "featureVersion", "behaviorLabel", "labelReason", *order]
    if frame.columns.tolist() != expected or frame["sampleId"].duplicated().any():
        raise ValueError(f"Invalid columns or sample IDs: {path}")
    if frame[["sampleId", "flowId", "scenarioPrototype", "labelReason"]].isna().any().any():
        raise ValueError(f"Missing metadata: {path}")
    features = frame[order].apply(pd.to_numeric, errors="raise").astype("float64")
    if np.isinf(features.to_numpy()).any():
        raise ValueError("Infinite feature")
    raw_labels = pd.to_numeric(frame["behaviorLabel"], errors="raise")
    if raw_labels.isna().any() or not raw_labels.isin([0, 1]).all():
        raise ValueError("Nonbinary label")
    labels = raw_labels.to_numpy(dtype=int)
    if not set(labels).issubset({0, 1}):
        raise ValueError("Nonbinary label")
    return frame, features, labels


def verify_jsonl_csv(data: Path, frames: dict[str, pd.DataFrame], order: list[str]) -> None:
    """Check the frozen event cases against the corresponding flow feature rows."""
    rows = {split: {row.sampleId: row for row in frame.itertuples(index=False)}
            for split, frame in frames.items()}
    seen: set[str] = set()
    with (data / "cases.jsonl").open(encoding="utf-8") as source:
        for line in source:
            case = json.loads(line)
            split, sample = case["split"], case["sampleId"]
            if split not in rows or sample not in rows[split] or sample in seen:
                raise ValueError(f"JSONL case missing or duplicate in CSV: {sample}")
            seen.add(sample)
            row = rows[split][sample]
            expected = (case["rawBehavior"]["flowId"], case["scenarioPrototype"],
                        case["scenarioCategory"], case["syntheticSeed"],
                        case["featureVersion"], case["behaviorModelLabel"]["value"],
                        case["behaviorModelLabel"]["reason"])
            actual = (row.flowId, row.scenarioPrototype, row.scenarioCategory,
                      row.syntheticSeed, row.featureVersion, row.behaviorLabel,
                      row.labelReason)
            if expected != actual:
                raise ValueError(f"JSONL metadata differs from CSV: {sample}")
            for key in order:
                source_value = case["expectedFeatures"][key]
                csv_value = getattr(row, key)
                if source_value is None:
                    if not pd.isna(csv_value):
                        raise ValueError(f"JSONL missing feature differs from CSV: {sample}/{key}")
                elif float(source_value) != float(csv_value):
                    raise ValueError(f"JSONL feature differs from CSV: {sample}/{key}")
    if seen != set().union(*(set(group) for group in rows.values())):
        raise ValueError("CSV sample absent from JSONL")


def misclassified_cases(frame: pd.DataFrame, scores: np.ndarray, threshold: float) -> list[dict[str, Any]]:
    result = []
    for index, row in frame.iterrows():
        prediction = int(scores[index] >= threshold)
        label = int(row["behaviorLabel"])
        if prediction != label:
            result.append({"sampleId": row["sampleId"], "prototype": row["scenarioPrototype"],
                           "label": label, "prediction": prediction,
                           "score": float(scores[index]), "labelReason": row["labelReason"]})
    return result


def verify_split(frame: pd.DataFrame, split: str, manifest: dict[str, Any], version: str) -> None:
    allowed = {item["id"] for item in manifest["prototypeCounts"] if item["split"] == split}
    if len(frame) != manifest["splitCounts"][split] or set(frame["scenarioPrototype"]) != allowed:
        raise ValueError(f"Wrong prototype split: {split}")
    if set(frame["featureVersion"]) != {version} or set(frame["syntheticSeed"]) != {manifest["seed"]}:
        raise ValueError(f"Wrong feature version or seed: {split}")
    expected_labels = {item["id"]: item["label"] for item in manifest["prototypeCounts"]}
    if any(row.behaviorLabel != expected_labels[row.scenarioPrototype] for row in frame.itertuples()):
        raise ValueError(f"Wrong prototype label: {split}")


def train_model(params: dict[str, Any], x: pd.DataFrame, y: np.ndarray,
                valid: tuple[pd.DataFrame, np.ndarray] | None = None) -> XGBClassifier:
    options = {**params, "objective": "binary:logistic", "eval_metric": "logloss",
               "missing": np.nan, "random_state": SEED, "n_jobs": 1,
               "tree_method": "hist", "subsample": 1, "colsample_bytree": 1,
               "verbosity": 0}
    if valid is not None:
        options["early_stopping_rounds"] = 15
    model = XGBClassifier(**options)
    if valid is None:
        model.fit(x, y, verbose=False)
    else:
        model.fit(x, y, eval_set=[valid], verbose=False)
    return model


def metrics(y: np.ndarray, scores: np.ndarray, threshold: float) -> dict[str, Any]:
    predicted = (scores >= threshold).astype(int)
    tn, fp, fn, tp = (int(v) for v in confusion_matrix(y, predicted, labels=[0, 1]).ravel())
    return {
        "count": int(len(y)), "threshold": threshold,
        "confusionMatrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "precision": float(precision_score(y, predicted, zero_division=0)),
        "recall": float(recall_score(y, predicted, zero_division=0)),
        "f1": float(f1_score(y, predicted, zero_division=0)),
        "falsePositiveRate": fp / (fp + tn) if fp + tn else 0.0,
        "prAuc": float(average_precision_score(y, scores)),
    }


def by_prototype(frame: pd.DataFrame, scores: np.ndarray, threshold: float) -> list[dict[str, Any]]:
    out = []
    for name, group in frame.groupby("scenarioPrototype", sort=True):
        positions = group.index.to_numpy()
        labels = group["behaviorLabel"].to_numpy(dtype=int)
        predicted = (scores[positions] >= threshold).astype(int)
        out.append({"prototype": name, "count": len(group), "label": int(labels[0]),
                    "meanScore": float(np.mean(scores[positions])),
                    "predictedPositive": int(predicted.sum()),
                    "misclassified": int(np.count_nonzero(predicted != labels)),
                    "misclassifiedSamples": group.loc[predicted != labels, "sampleId"].tolist()})
    return out


def rank(item: dict[str, Any]) -> tuple[float, ...]:
    m = item["metrics"]
    p = item["params"]
    return (m["f1"], -m["falsePositiveRate"], m["recall"],
            -p["max_depth"], -p["min_child_weight"], -p["reg_lambda"],
            -p["n_estimators"], -p["learning_rate"], -item["threshold"])


def fixture_scores(model: XGBClassifier, order: list[str]) -> list[dict[str, Any]]:
    result = []
    for name in ("normal_transfer.json", "suspicious_behavior_transfer.json",
                 "repeated_without_hesitation_transfer.json"):
        case = json.loads((PACKAGE / "fixtures" / name).read_text(encoding="utf-8"))
        if case["featureVersion"] != json.loads((PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))["featureVersion"]:
            raise ValueError("Fixture feature version mismatch")
        values = [np.nan if case["expectedFeatures"][key] is None else float(case["expectedFeatures"][key])
                  for key in order]
        features = pd.DataFrame([values], columns=order, dtype="float64")
        result.append({"caseId": case["caseId"], "fixture": name,
                       "behaviorLabel": case["behaviorModelLabel"]["value"],
                       "expectedPolicy": case["expectedPolicy"]["decision"],
                       "modelScore": float(model.predict_proba(features)[0, 1])})
    return result


def run(data: Path = DEFAULT_DATA, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    schema = json.loads((PACKAGE / "feature_schema.json").read_text(encoding="utf-8"))
    manifest = check_inputs(data, schema)
    order = schema["modelInputOrder"]
    train, x_train, y_train = load_split(data, "train", order)
    valid, x_valid, y_valid = load_split(data, "validation", order)
    verify_split(train, "train", manifest, schema["featureVersion"])
    verify_split(valid, "validation", manifest, schema["featureVersion"])
    if set(train["scenarioPrototype"]) & set(valid["scenarioPrototype"]):
        raise ValueError("Prototype leakage")
    if set(train["flowId"]) & set(valid["flowId"]):
        raise ValueError("Flow leakage")
    if any(set(y) != {0, 1} for y in (y_train, y_valid)):
        raise ValueError("Both labels required")

    baseline = train_model(BASELINE, x_train, y_train)
    baseline_valid_scores = baseline.predict_proba(x_valid)[:, 1]
    base_valid = metrics(y_valid, baseline_valid_scores, 0.5)
    baseline_item = {"name": "baseline", "params": BASELINE, "threshold": 0.5,
                     "metrics": base_valid, "bestIteration": None}
    candidates = []
    selected_item = baseline_item
    selected_model = baseline
    for depth, child, reg, rate in itertools.product((1, 2), (1, 3), (1, 5), (0.05, 0.1)):
        params = {"max_depth": depth, "min_child_weight": child, "reg_lambda": reg,
                  "learning_rate": rate, "n_estimators": 120}
        model = train_model(params, x_train, y_train, (x_valid, y_valid))
        scores = model.predict_proba(x_valid)[:, 1]
        for threshold in THRESHOLDS:
            item = {"name": "candidate", "params": params, "threshold": threshold,
                    "metrics": metrics(y_valid, scores, threshold),
                    "bestIteration": int(model.best_iteration)}
            candidates.append(item)
            if item["metrics"]["falsePositiveRate"] <= 0.25 and rank(item) > rank(selected_item):
                selected_item = item
                selected_model = model
    selected_threshold = selected_item["threshold"]
    selected_valid_scores = selected_model.predict_proba(x_valid)[:, 1]
    eligible = [item for item in candidates if item["metrics"]["falsePositiveRate"] <= 0.25]

    # The test CSV is first opened after all model and threshold selection above.
    test, x_test, y_test = load_split(data, "test", order)
    verify_split(test, "test", manifest, schema["featureVersion"])
    if set(test["scenarioPrototype"]) & set(train["scenarioPrototype"]) | set(test["scenarioPrototype"]) & set(valid["scenarioPrototype"]):
        raise ValueError("Prototype leakage into test")
    if set(test["flowId"]) & set(train["flowId"]) | set(test["flowId"]) & set(valid["flowId"]):
        raise ValueError("Flow leakage into test")
    verify_jsonl_csv(data, {"train": train, "validation": valid, "test": test}, order)
    base_test_scores = baseline.predict_proba(x_test)[:, 1]
    selected_test_scores = selected_model.predict_proba(x_test)[:, 1]

    output.mkdir(parents=True, exist_ok=True)
    baseline.save_model(output / "baseline_model.json")
    selected_model.save_model(output / "model.json")
    loaded = XGBClassifier()
    loaded.load_model(output / "model.json")
    if not np.array_equal(loaded.predict_proba(x_test), selected_model.predict_proba(x_test)):
        raise ValueError("Reloaded model predictions differ")
    fixed = fixture_scores(loaded, order)
    config = {
        "issue": 896, "featureVersion": schema["featureVersion"], "featureOrder": order,
        "dataConfigVersion": manifest["configVersion"], "dataSeed": manifest["seed"],
        "splitCounts": manifest["splitCounts"], "prototypeSplits": manifest["prototypeCounts"],
        "dataHashes": {"manifest.json": digest(data / "manifest.json"),
                       "generation_config.json": digest(data / "generation_config.json"),
                       **{name: digest(data / name) for name in manifest["outputSha256"]}},
        "featureSchemaSha256": digest(PACKAGE / "feature_schema.json"),
        "fixedFixtureSha256": manifest["fixedFixtureSha256"],
        "missingValueEncoding": schema["modelMissingValueEncoding"],
        "trainingSeed": SEED,
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "xgboost": xgboost.__version__,
                     "scikitLearn": sklearn.__version__},
        "baselineParams": BASELINE, "candidateGrid": {
            "max_depth": [1, 2], "min_child_weight": [1, 3], "reg_lambda": [1, 5],
            "learning_rate": [0.05, 0.1], "n_estimators": 120,
            "early_stopping_rounds": 15, "thresholds": list(THRESHOLDS)},
        "commonModelParams": {"objective": "binary:logistic", "eval_metric": "logloss",
                              "missing": "numpy.nan", "random_state": SEED, "n_jobs": 1,
                              "tree_method": "hist", "subsample": 1, "colsample_bytree": 1},
        "selectionRule": "Validation FPR <= 0.25; maximize F1, then minimize FPR, maximize recall, minimize complexity. Keep baseline unless strictly better.",
        "selected": {"name": selected_item["name"], "params": selected_item["params"],
                     "threshold": selected_threshold, "bestIteration": selected_item["bestIteration"]},
        "modelSha256": digest(output / "model.json"),
        "baselineModelSha256": digest(output / "baseline_model.json"),
    }
    write_json(output / "training_config.json", config)
    evaluation = {
        "issue": 896,
        "metricDefinitions": {"positiveLabel": 1, "prAuc": "sklearn.average_precision_score",
                              "falsePositiveRate": "FP/(FP+TN)"},
        "selection": {"name": selected_item["name"], "validationRule": config["selectionRule"],
                      "improvedOnValidation": selected_item["name"] != "baseline",
                      "eligibleCandidateCount": len(eligible),
                      "selectedMeetsFprLimit": selected_item["metrics"]["falsePositiveRate"] <= 0.25,
                      "baselineValidation": base_valid,
                      "selectedValidation": metrics(y_valid, selected_valid_scores, selected_threshold)},
        "candidateResults": candidates,
        "baseline": {
            "train": metrics(y_train, baseline.predict_proba(x_train)[:, 1], 0.5),
            "validation": base_valid,
            "test": metrics(y_test, base_test_scores, 0.5),
            "validationByPrototype": by_prototype(valid, baseline_valid_scores, 0.5),
            "validationErrors": misclassified_cases(valid, baseline_valid_scores, 0.5),
            "testByPrototype": by_prototype(test, base_test_scores, 0.5)},
        "selected": {
            "train": metrics(y_train, selected_model.predict_proba(x_train)[:, 1], selected_threshold),
            "validation": metrics(y_valid, selected_valid_scores, selected_threshold),
            "test": metrics(y_test, selected_test_scores, selected_threshold),
            "validationByPrototype": by_prototype(valid, selected_valid_scores, selected_threshold),
            "validationErrors": misclassified_cases(valid, selected_valid_scores, selected_threshold),
            "testByPrototype": by_prototype(test, selected_test_scores, selected_threshold)},
        "fixedFixtureInferenceAfterReload": fixed,
        "specialCases": {name: {
            "baseline": next(item for item in by_prototype(frame, scores, threshold) if item["prototype"] == name),
            "selected": next(item for item in by_prototype(frame, selected_scores, selected_t) if item["prototype"] == name),
        } for name, frame, scores, selected_scores, threshold, selected_t in (
            ("normal_long_confirmation", train, baseline.predict_proba(x_train)[:, 1], selected_model.predict_proba(x_train)[:, 1], 0.5, selected_threshold),
            ("legitimate_amount_correction", valid, baseline_valid_scores, selected_valid_scores, 0.5, selected_threshold),
            ("normal_missing_active_seconds", test, base_test_scores, selected_test_scores, 0.5, selected_threshold),
            ("scripted_missing_active_seconds", test, base_test_scores, selected_test_scores, 0.5, selected_threshold),
            ("repeated_transfer_without_behavioral_hesitation", train, baseline.predict_proba(x_train)[:, 1], selected_model.predict_proba(x_train)[:, 1], 0.5, selected_threshold),
            ("normal_familiar_split_transfer", test, base_test_scores, selected_test_scores, 0.5, selected_threshold),
        )},
        "limitation": "Metrics are for authored synthetic behavior labels, not actual fraud detection performance or a fraud probability. Shared prototype variants are correlated; test prototypes are few.",
        "policyIndependence": "Server A/B holds are independent of XGBoost scores and labels.",
    }
    write_json(output / "evaluation.json", evaluation)
    return evaluation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = run(args.data, args.output)
    print(json.dumps({"selection": result["selection"],
                      "baselineTest": result["baseline"]["test"],
                      "selectedTest": result["selected"]["test"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
