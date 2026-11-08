"""Validated inference with the selected synthetic behavior model."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from xgboost import XGBClassifier


PACKAGE = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE / "inference_config.json"


class InferenceError(Exception):
    """Base class for errors that the HTTP layer can map to its contract."""


class InvalidRequest(InferenceError):
    pass


class FeatureVersionMismatch(InferenceError):
    pass


class ModelUnavailable(InferenceError):
    pass


class ModelMissing(ModelUnavailable):
    pass


class ModelCorrupt(ModelUnavailable):
    pass


class ModelVersionMismatch(ModelUnavailable):
    pass


class InferenceFailed(InferenceError):
    pass


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ModelMissing(f"Missing artifact: {path}") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ModelCorrupt(f"Unreadable artifact: {path}") from exc
    if not isinstance(value, dict):
        raise ModelCorrupt(f"Artifact is not an object: {path}")
    return value


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError as exc:
        raise ModelMissing(f"Missing artifact: {path}") from exc
    except OSError as exc:
        raise ModelCorrupt(f"Unreadable artifact: {path}") from exc


class BehaviorScorer:
    def __init__(self, config_path: Path = DEFAULT_CONFIG) -> None:
        config_path = Path(config_path).resolve()
        config = _read_json(config_path)
        base = config_path.parent
        try:
            model_path = base / config["modelPath"]
            training_path = base / config["trainingConfigPath"]
            schema_path = base / config["featureSchemaPath"]
            self.model_version = config["modelVersion"]
            self.feature_version = config["featureVersion"]
            expected_model_hash = config["modelSha256"]
            expected_schema_hash = config["featureSchemaSha256"]
        except (KeyError, TypeError) as exc:
            raise ModelCorrupt("Incomplete inference configuration") from exc
        if not all(isinstance(v, str) and v for v in (
            self.model_version, self.feature_version, expected_model_hash, expected_schema_hash
        )):
            raise ModelCorrupt("Invalid inference configuration")

        schema = _read_json(schema_path)
        training = _read_json(training_path)
        if _sha256(schema_path) != expected_schema_hash:
            raise ModelVersionMismatch("Feature schema hash differs from deployment configuration")
        if _sha256(model_path) != expected_model_hash:
            raise ModelVersionMismatch("Model hash differs from deployment configuration")
        if training.get("modelSha256") != expected_model_hash:
            raise ModelVersionMismatch("Model hash differs from training record")
        if training.get("featureVersion") != self.feature_version or schema.get("featureVersion") != self.feature_version:
            raise ModelVersionMismatch("Feature version differs from training record or schema")
        order = schema.get("modelInputOrder")
        if (not isinstance(order, list) or len(order) != 5 or
                not all(isinstance(name, str) for name in order) or len(set(order)) != 5 or
                training.get("featureOrder") != order):
            raise ModelVersionMismatch("Feature order differs from training record")
        self.order = tuple(order)
        self.model = XGBClassifier()
        try:
            self.model.load_model(model_path)
        except Exception as exc:
            raise ModelCorrupt("XGBoost cannot load the selected model") from exc
        if list(self.model.feature_names_in_) != order:
            raise ModelVersionMismatch("Model feature names differ from schema")

    def predict(self, request: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(request, Mapping) or set(request) != {
            "transferHoldId", "flowId", "featureVersion", "features"
        }:
            raise InvalidRequest("Request fields must match the inference contract")
        hold_id = request["transferHoldId"]
        if type(hold_id) is not int or hold_id < 1 or hold_id > 2**63 - 1:
            raise InvalidRequest("transferHoldId must be a positive Long")
        flow_id = request["flowId"]
        if not isinstance(flow_id, str):
            raise InvalidRequest("flowId must be a UUID")
        try:
            if str(uuid.UUID(flow_id)) != flow_id.lower():
                raise ValueError("noncanonical UUID")
        except ValueError as exc:
            raise InvalidRequest("flowId must be a UUID") from exc
        version = request["featureVersion"]
        if not isinstance(version, str) or not version:
            raise InvalidRequest("featureVersion is required")
        if version != self.feature_version:
            raise FeatureVersionMismatch("Feature version does not match the loaded model")
        features = request["features"]
        if not isinstance(features, Mapping) or set(features) != set(self.order):
            raise InvalidRequest("Exactly the five defined features are required")
        values = []
        for name in self.order:
            value = features[name]
            if value is None:
                if name not in ("confirmActiveSeconds", "recipientConfirmSeconds"):
                    raise InvalidRequest(f"{name} cannot be null")
                values.append(np.nan)
                continue
            if type(value) is not int or value < 0:
                raise InvalidRequest(f"{name} must be a nonnegative integer")
            if name in ("backCount", "amountRevisionCount") and value > 100:
                raise InvalidRequest(f"{name} exceeds 100")
            if name == "confirmActiveSeconds" and value > 1800:
                raise InvalidRequest("confirmActiveSeconds exceeds 1800")
            try:
                numeric = float(value)
            except OverflowError as exc:
                raise InvalidRequest(f"{name} cannot be represented as a model input") from exc
            if not math.isfinite(numeric):
                raise InvalidRequest(f"{name} cannot be represented as a model input")
            values.append(numeric)
        if (features["recipientConfirmSeconds"] is not None and
                features["recipientConfirmSeconds"] > features["totalFlowSeconds"]):
            raise InvalidRequest("recipientConfirmSeconds exceeds totalFlowSeconds")
        try:
            frame = pd.DataFrame([values], columns=self.order, dtype="float64")
            score = float(self.model.predict_proba(frame)[0, 1])
        except Exception as exc:
            raise InferenceFailed("Model prediction failed") from exc
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise InferenceFailed("Model returned an invalid score")
        return {"transferHoldId": hold_id, "flowId": flow_id,
                "behaviorRiskScore": score, "modelVersion": self.model_version,
                "featureVersion": self.feature_version}
