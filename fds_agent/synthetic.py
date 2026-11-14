"""Reproducible P6 behavior cases and flow-level CSVs for issue #895.

The policy annotations are independently calculated reference expectations.
They are not model labels and this module does not implement the server hook.
"""

# 시드와 원형 설정에서 원본 행동 사건과 flow별 피처 CSV를 재생성한다.

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import uuid
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


PACKAGE_DIR = Path(__file__).resolve().parent
REQUESTED_AT = datetime.fromisoformat("2026-11-03T13:00:00.000+09:00")
QUERY_AT = REQUESTED_AT + timedelta(milliseconds=100)
RECEIVED_AT = REQUESTED_AT - timedelta(seconds=5)
FINAL_EVENT_AT = REQUESTED_AT - timedelta(seconds=10)
ALLOWED_TYPES = {"IMMEDIATE", "RESERVED", "AUTOMATIC"}
EVENT_STEPS = {
    "TRANSFER_ENTER": "D-01",
    "RECIPIENT_CONFIRMED": "D-01",
    "AMOUNT_EDITED": "D-01",
    "STEP_BACK": "D-01",
    "CONFIRM_ENTER": "D-02",
    "CONFIRM_LEAVE": "D-02",
    "SUBMIT_REQUESTED": "D-02",
}


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _stamp(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds")


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError(f"Offset is required: {value}")
    return parsed


def visible_seconds(intervals_ms: list[int]) -> int:
    """Floor only after summing every visible performance.now() interval."""
    if any(value < 0 for value in intervals_ms):
        raise ValueError("Visible intervals must be nonnegative")
    return sum(intervals_ms) // 1000


def extract_features(raw: dict[str, Any], feature_order: list[str]) -> dict[str, int | None]:
    events = raw["finalBatch"]["events"]
    endpoints = {event["eventType"]: _parse(event["occurredAt"]) for event in events}
    batch = raw["finalBatch"]
    result: dict[str, int | None] = {
        "backCount": sum(event["eventType"] == "STEP_BACK" for event in events),
        "amountRevisionCount": sum(event["eventType"] == "AMOUNT_EDITED" for event in events),
        "confirmActiveSeconds": batch.get("confirmActiveSeconds"),
        "recipientConfirmSeconds": (
            endpoints["RECIPIENT_CONFIRMED"] - endpoints["TRANSFER_ENTER"]
        ) // timedelta(seconds=1),
        "totalFlowSeconds": (
            endpoints["SUBMIT_REQUESTED"] - endpoints["TRANSFER_ENTER"]
        ) // timedelta(seconds=1),
    }
    if set(result) != set(feature_order):
        raise ValueError("Feature names differ from the schema")
    return {name: result[name] for name in feature_order}


def _success(ref_id: str, amount: int, when: str, linked: bool = False) -> dict[str, Any]:
    return {
        "refId": ref_id,
        "sourceToken": "A1",
        "recipientToken": "R1",
        "type": "IMMEDIATE",
        "amountWon": amount,
        "transferredAt": when,
        "invalidatedAt": None,
        "linkedHesitation": linked,
    }


def policy_input(template: str, fixtures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if template in fixtures:
        return deepcopy(fixtures[template]["policyInput"])
    history: list[dict[str, Any]] = []
    prior = False
    amount = 500_000
    if template in {"C04", "C27", "C28"}:
        history = [
            _success("S-1", 500_000, "2026-11-03T12:55:00.000+09:00", template == "C04"),
            _success("S-2", 500_000, "2026-11-03T12:57:00.000+09:00"),
        ]
    elif template == "C18":
        history = [
            _success("S-early", 100_000, "2026-11-03T12:40:00.000+09:00"),
            _success("S-1", 1_000_000, "2026-11-03T12:55:00.000+09:00"),
            _success("S-2", 1_000_000, "2026-11-03T12:57:00.000+09:00"),
        ]
        amount = 1_000_000
        prior = True
    elif template != "single":
        raise ValueError(f"Unknown policy template: {template}")
    return {
        "customerId": "C1",
        "recipientToken": "R1",
        "committedSuccesses": history,
        "currentUnexecutedRequest": {
            "sourceToken": "A1",
            "amountWon": amount,
            "requestedAt": _stamp(REQUESTED_AT),
        },
        "queryAt": _stamp(QUERY_AT),
        "hasSucceededBeforeFirstInWindow": prior,
    }


def expected_policy(features: dict[str, int | None], policy: dict[str, Any]) -> dict[str, Any]:
    current = policy["currentUnexecutedRequest"]
    since = _parse(current["requestedAt"]) - timedelta(minutes=10)
    query_at = _parse(policy["queryAt"])
    if query_at < _parse(current["requestedAt"]):
        raise ValueError("Hook query cannot precede the current request")
    if any(_parse(item["transferredAt"]) > query_at for item in policy["committedSuccesses"]):
        raise ValueError("Committed history cannot occur after the hook query")
    successes = [
        item
        for item in policy["committedSuccesses"]
        if item["recipientToken"] == policy["recipientToken"]
        and item["type"] in ALLOWED_TYPES
        and item["invalidatedAt"] is None
        and _parse(item["transferredAt"]) >= since
    ]
    count = len(successes) + 1
    amount = sum(item["amountWon"] for item in successes) + current["amountWon"]
    true_conditions = sum(
        (
            features["backCount"] is not None and features["backCount"] >= 2,
            features["amountRevisionCount"] is not None and features["amountRevisionCount"] >= 2,
            features["confirmActiveSeconds"] is not None and features["confirmActiveSeconds"] >= 60,
        )
    )
    hesitation = true_conditions >= 2
    in_window = hesitation or any(item["linkedHesitation"] for item in successes)
    new_recipient = not policy["hasSucceededBeforeFirstInWindow"]
    a = in_window and new_recipient and count >= 3 and amount >= 1_500_000
    b = count >= 3 and amount >= 3_000_000
    return {
        "sinceInclusive": _stamp(since),
        "endTimeUpperBound": None,
        "committedSuccessCount": len(successes),
        "currentRequestAdditions": 1,
        "count10m": count,
        "amount10mWon": amount,
        "hesitationWarning": hesitation,
        "hesitationInWindow": in_window,
        "newRecipientAtWindowStart": new_recipient,
        "A": a,
        "B": b,
        "decision": "HOLD(A)" if a else "HOLD(B)" if b else "CONTINUE",
    }


def _flow(prototype: dict[str, Any], seed: int, index: int) -> dict[str, Any]:
    blueprint = prototype["behavior"]
    rng_seed = int.from_bytes(
        hashlib.sha256(f"{seed}:{prototype['id']}:{index}".encode("utf-8")).digest()[:8], "big"
    )
    rng = random.Random(rng_seed)
    flow_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"p6-synthetic:{seed}:{prototype['id']}:{index}"))
    recipient_ms = (blueprint["recipientSeconds"] + rng.randint(-2, 2)) * 1000
    submitted_active = blueprint["activeMilliseconds"]
    active_ms = (
        rng.randint(8_000, 14_000)
        if submitted_active is None
        else max(0, submitted_active + rng.randint(-1_500, 1_500))
    )
    hidden_ms = (
        max(0, blueprint["hiddenMilliseconds"] + rng.randint(-2_000, 2_000))
        if blueprint["hiddenMilliseconds"]
        else 0
    )
    backs = blueprint["backCount"]
    revisions = blueprint["revisionCount"]
    elapsed = 0
    timed_events: list[tuple[int, str]] = [(elapsed, "TRANSFER_ENTER")]
    elapsed += recipient_ms
    timed_events.append((elapsed, "RECIPIENT_CONFIRMED"))
    elapsed += 2_000
    if backs == 0:
        for _ in range(revisions):
            elapsed += 1_000
            timed_events.append((elapsed, "AMOUNT_EDITED"))
        elapsed += 2_000
    per_visit = [active_ms // (backs + 1)] * (backs + 1)
    per_visit[-1] += active_ms % (backs + 1)
    visibility: list[list[dict[str, Any]]] = []
    intervals: list[int] = []
    for visit, active_part in enumerate(per_visit):
        timed_events.append((elapsed, "CONFIRM_ENTER"))
        hidden_part = hidden_ms if visit == backs else 0
        if hidden_part:
            first = active_part // 2
            second = active_part - first
            segments = [
                {"state": "visible", "durationMs": first},
                {"state": "hidden", "durationMs": hidden_part},
                {"state": "visible", "durationMs": second},
            ]
            intervals.extend([first, second])
        else:
            segments = [{"state": "visible", "durationMs": active_part}]
            intervals.append(active_part)
        visibility.append(segments)
        elapsed += active_part + hidden_part
        timed_events.append((elapsed, "CONFIRM_LEAVE"))
        if visit < backs:
            elapsed += 1_000
            timed_events.append((elapsed, "STEP_BACK"))
            edit_count = revisions // backs + (visit < revisions % backs)
            for _ in range(edit_count):
                elapsed += 1_000
                timed_events.append((elapsed, "AMOUNT_EDITED"))
            elapsed += 2_000
    elapsed += 2_000
    timed_events.append((elapsed, "SUBMIT_REQUESTED"))
    flow_start = FINAL_EVENT_AT - timedelta(milliseconds=elapsed)
    events = [
        {
            "flowId": flow_id,
            "seqNo": number,
            "eventType": event_type,
            "occurredAt": _stamp(flow_start + timedelta(milliseconds=at_ms)),
            "step": EVENT_STEPS[event_type],
        }
        for number, (at_ms, event_type) in enumerate(timed_events, 1)
    ]
    batch: dict[str, Any] = {"events": events}
    if submitted_active is not None:
        batch["confirmActiveSeconds"] = visible_seconds(intervals)
    return {
        "flowId": flow_id,
        "serverReceipt": {
            "firstReceivedAt": _stamp(RECEIVED_AT),
            "finalBatchReceivedAt": _stamp(RECEIVED_AT),
        },
        "finalBatch": batch,
        "visibleConfirmIntervalsMs": intervals,
        "confirmVisibilitySegmentsMs": visibility,
    }


def _validate_flow(raw: dict[str, Any]) -> None:
    batch = raw["finalBatch"]
    events = batch["events"]
    if len(events) > 100 or len(_json_bytes(batch)) > 32 * 1024:
        raise ValueError("Event API size limit exceeded")
    received = _parse(raw["serverReceipt"]["finalBatchReceivedAt"])
    first = _parse(raw["serverReceipt"]["firstReceivedAt"])
    if not first <= received <= first + timedelta(minutes=30):
        raise ValueError("Flow receipt outside 30-minute validity")
    if events[0]["eventType"] != "TRANSFER_ENTER" or events[-1]["eventType"] != "SUBMIT_REQUESTED":
        raise ValueError("Incomplete event flow")
    previous = None
    open_confirm = False
    for number, event in enumerate(events, 1):
        occurred = _parse(event["occurredAt"])
        if (
            event["flowId"] != raw["flowId"]
            or event["seqNo"] != number
            or event["eventType"] not in EVENT_STEPS
            or event["step"] != EVENT_STEPS[event["eventType"]]
            or not received - timedelta(minutes=30) <= occurred <= received + timedelta(minutes=5)
            or (previous is not None and occurred < previous)
        ):
            raise ValueError("Invalid event sequence or receipt window")
        previous = occurred
        if event["eventType"] == "CONFIRM_ENTER":
            if open_confirm:
                raise ValueError("Nested confirmation visit")
            open_confirm = True
        elif event["eventType"] == "CONFIRM_LEAVE":
            if not open_confirm:
                raise ValueError("Unpaired confirmation leave")
            open_confirm = False
    if open_confirm:
        raise ValueError("Unclosed confirmation visit")
    if "confirmActiveSeconds" in batch:
        if not 0 <= batch["confirmActiveSeconds"] <= 1800:
            raise ValueError("Submitted active time outside 0..1800")
        if batch["confirmActiveSeconds"] != visible_seconds(raw["visibleConfirmIntervalsMs"]):
            raise ValueError("Visible time and submitted active time differ")
    if "confirmVisibilitySegmentsMs" in raw:
        visits = raw["confirmVisibilitySegmentsMs"]
        if len(visits) != sum(event["eventType"] == "CONFIRM_ENTER" for event in events):
            raise ValueError("Visibility visit count differs")
        if [
            segment["durationMs"]
            for visit in visits
            for segment in visit
            if segment["state"] == "visible"
        ] != raw["visibleConfirmIntervalsMs"]:
            raise ValueError("Visibility segment totals differ")


def _load_inputs(config_path: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    schema = json.loads((PACKAGE_DIR / "feature_schema.json").read_text(encoding="utf-8"))
    fixture_paths = {
        "C01": PACKAGE_DIR / "fixtures" / "normal_transfer.json",
        "C11": PACKAGE_DIR / "fixtures" / "suspicious_behavior_transfer.json",
        "C05": PACKAGE_DIR / "fixtures" / "repeated_without_hesitation_transfer.json",
    }
    fixtures = {case_id: json.loads(path.read_text(encoding="utf-8")) for case_id, path in fixture_paths.items()}
    if config["featureVersion"] != schema["featureVersion"]:
        raise ValueError("Config and feature schema versions differ")
    order = schema["modelInputOrder"]
    if [item["name"] for item in schema["features"]] != order:
        raise ValueError("Feature schema order differs")
    if [item["order"] for item in schema["features"]] != list(range(len(order))):
        raise ValueError("Feature schema positions are not sequential")
    prototypes = config["prototypes"]
    if len({item["id"] for item in prototypes}) != len(prototypes):
        raise ValueError("Duplicate prototype IDs")
    if config["targetRows"] != len(prototypes) * config["samplesPerPrototype"]:
        raise ValueError("Configured target count differs")
    if config["samplesPerPrototype"] < 1:
        raise ValueError("Each prototype needs at least one sample")
    if {item["split"] for item in prototypes} != {"train", "validation", "test"}:
        raise ValueError("Train, validation, and test must all be present")
    if any(item["label"] not in (0, 1) or not item["reason"] for item in prototypes):
        raise ValueError("Each prototype needs a binary label and reason")
    if {item["fixedFixture"] for item in prototypes if "fixedFixture" in item} != {
        "normal_transfer.json",
        "suspicious_behavior_transfer.json",
        "repeated_without_hesitation_transfer.json",
    }:
        raise ValueError("Three fixed fixtures must be reproduced")
    return config, schema, fixtures


def generate(config_path: Path, output_dir: Path) -> dict[str, Any]:
    """Write canonical JSONL, split CSVs, and a manifest; return the manifest."""
    config_path = config_path.resolve()
    output_dir = output_dir.resolve()
    if output_dir == PACKAGE_DIR or output_dir.is_relative_to(PACKAGE_DIR / "fixtures"):
        raise ValueError("Output must not overwrite package or fixed fixtures")
    config, schema, fixtures = _load_inputs(config_path)
    feature_order = schema["modelInputOrder"]
    records: list[dict[str, Any]] = []
    for prototype in config["prototypes"]:
        for index in range(config["samplesPerPrototype"]):
            if index == 0 and "fixedFixture" in prototype:
                fixed = deepcopy(fixtures[prototype["policyTemplate"]])
                raw = fixed["rawBehavior"]
                policy = fixed["policyInput"]
                source_fixture = prototype["fixedFixture"]
                case_id = fixed["caseId"]
                model_label = deepcopy(fixed["behaviorModelLabel"])
                model_label["reason"] = prototype["reason"]
            else:
                raw = _flow(prototype, config["seed"], index)
                policy = policy_input(prototype["policyTemplate"], fixtures)
                source_fixture = None
                case_id = None
                model_label = {
                    "value": prototype["label"],
                    "meaning": (
                        "ordinary scripted behavior"
                        if prototype["label"] == 0
                        else "scripted suspicious behavior"
                    ),
                    "reason": prototype["reason"],
                }
            _validate_flow(raw)
            features = extract_features(raw, feature_order)
            expectation = expected_policy(features, policy)
            if source_fixture:
                if (
                    features != fixed["expectedFeatures"]
                    or expectation != fixed["expectedPolicy"]
                    or fixed["behaviorModelLabel"]["value"] != prototype["label"]
                    or fixed["scenarioPrototype"] != prototype["id"]
                ):
                    raise ValueError(f"Fixed fixture diverged: {source_fixture}")
            record = {
                "sampleId": f"p6s-{prototype['id']}-{index:03d}",
                "caseId": case_id,
                "scenarioPrototype": prototype["id"],
                "scenarioCategory": prototype["category"],
                "split": prototype["split"],
                "syntheticSeed": config["seed"],
                "featureVersion": schema["featureVersion"],
                "sourceFixture": source_fixture,
                "rawBehavior": raw,
                "expectedFeatures": features,
                "policyInput": policy,
                "expectedPolicy": expectation,
                "behaviorModelLabel": model_label,
            }
            records.append(record)
    output_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    config_bytes = config_path.read_bytes()
    (output_dir / "generation_config.json").write_bytes(config_bytes)
    files["generation_config.json"] = _sha256(config_bytes)
    jsonl = b"".join(_json_bytes(record) for record in records)
    (output_dir / "cases.jsonl").write_bytes(jsonl)
    files["cases.jsonl"] = _sha256(jsonl)
    csv_columns = [
        "sampleId",
        "flowId",
        "scenarioPrototype",
        "scenarioCategory",
        "syntheticSeed",
        "featureVersion",
        "behaviorLabel",
        "labelReason",
        *feature_order,
    ]
    for split in ("train", "validation", "test"):
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(csv_columns)
        for record in records:
            if record["split"] != split:
                continue
            writer.writerow(
                [
                    record["sampleId"],
                    record["rawBehavior"]["flowId"],
                    record["scenarioPrototype"],
                    record["scenarioCategory"],
                    record["syntheticSeed"],
                    record["featureVersion"],
                    record["behaviorModelLabel"]["value"],
                    record["behaviorModelLabel"]["reason"],
                    *(
                        "" if record["expectedFeatures"][name] is None else record["expectedFeatures"][name]
                        for name in feature_order
                    ),
                ]
            )
        filename = f"features_{split}.csv"
        data = buffer.getvalue().encode("utf-8")
        (output_dir / filename).write_bytes(data)
        files[filename] = _sha256(data)
    split_counts = dict(sorted(Counter(record["split"] for record in records).items()))
    label_counts = dict(
        sorted(Counter(str(record["behaviorModelLabel"]["value"]) for record in records).items())
    )
    decision_counts = dict(
        sorted(Counter(record["expectedPolicy"]["decision"] for record in records).items())
    )
    prototype_counts = [
        {
            "id": item["id"],
            "split": item["split"],
            "category": item["category"],
            "label": item["label"],
            "count": config["samplesPerPrototype"],
        }
        for item in config["prototypes"]
    ]
    manifest = {
        "configVersion": config["configVersion"],
        "featureVersion": schema["featureVersion"],
        "seed": config["seed"],
        "targetRows": config["targetRows"],
        "actualRows": len(records),
        "splitCounts": split_counts,
        "behaviorLabelCounts": label_counts,
        "policyDecisionCounts": decision_counts,
        "prototypeCounts": prototype_counts,
        "modelInputOrder": feature_order,
        "configSha256": _sha256(config_bytes),
        "featureSchemaSha256": _sha256((PACKAGE_DIR / "feature_schema.json").read_bytes()),
        "fixedFixtureSha256": {
            item["fixedFixture"]: _sha256((PACKAGE_DIR / "fixtures" / item["fixedFixture"]).read_bytes())
            for item in config["prototypes"]
            if "fixedFixture" in item
        },
        "outputSha256": files,
    }
    (output_dir / "manifest.json").write_bytes(
        (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=PACKAGE_DIR / "synthetic_config.json")
    parser.add_argument("--output", type=Path, default=PACKAGE_DIR / "data" / "synthetic")
    args = parser.parse_args()
    manifest = generate(args.config, args.output)
    print(
        f"generated {manifest['actualRows']} rows with seed {manifest['seed']}: "
        f"{manifest['splitCounts']}"
    )


if __name__ == "__main__":
    main()
