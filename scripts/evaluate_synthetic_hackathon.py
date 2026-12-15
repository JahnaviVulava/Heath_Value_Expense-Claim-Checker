"""Evaluate only the isolated synthetic dataset; test labels need explicit final evaluation."""

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "synthetic_hackathon"
CLAIMS_PATH = DATA / "generated" / "claims.json"
SPLIT_PATH = DATA / "splits" / "claim_splits.csv"
DEV_LABELS = DATA / "labels" / "development_labels.csv"
TEST_LABELS = DATA / "labels" / "sealed_test_labels.csv"
PREDICTIONS = DATA / "predictions" / "sealed_test_predictions.csv"
CLASSES = ("APPROVE", "NEEDS_INFO", "REJECT")
TARGET_DATABASE = "expense_task5b_benchmark"


class EvaluationError(RuntimeError):
    pass


def _read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def _unique(values, name):
    values = [str(value or "").strip() for value in values]
    if any(not value for value in values) or len(values) != len(set(values)):
        raise EvaluationError(f"{name} has blank or duplicate claim IDs.")
    return values


def _database_config():
    from app.config import DATABASE_BACKEND, DATABASE_URL
    if DATABASE_BACKEND != "postgresql" or not DATABASE_URL:
        raise EvaluationError("Set DATABASE_BACKEND=postgresql and DATABASE_URL for the new synthetic benchmark DB.")
    try:
        parsed = urlsplit(DATABASE_URL)
        parsed.port
        target = unquote(parsed.path.lstrip("/"))
    except ValueError:
        target = ""
    if target != TARGET_DATABASE:
        raise EvaluationError(f"Refusing target; DATABASE_URL must name {TARGET_DATABASE}.")
    from app.db import connect_postgres
    with connect_postgres() as connection:
        actual = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != TARGET_DATABASE:
            raise EvaluationError("Connected database did not match the confirmed synthetic benchmark target.")


def _load_claims_and_splits():
    claims = json.loads(CLAIMS_PATH.read_text(encoding="utf-8"))
    split_rows = _read_csv(SPLIT_PATH)
    claim_ids = _unique((row.get("claim_id") for row in claims), "synthetic claims")
    split_ids = _unique((row.get("claim_id") for row in split_rows), "synthetic split manifest")
    if set(claim_ids) != set(split_ids):
        raise EvaluationError("Synthetic claim IDs and split IDs do not match exactly.")
    return claims, {row["claim_id"]: row["split"] for row in split_rows}


def _predict(claims):
    _database_config()
    from app.service import evaluate_claim
    from app.kickoff_policy import apply_operational_rules
    predictions = []
    for claim in claims:
        result = evaluate_claim(claim)
        result = apply_operational_rules(claim, result)
        rules = [re.match(r"(B\d+)", rule).group(1) for rule in result["policy_rules"]
                 if re.match(r"B\d+", rule)]
        predictions.append({
            "claim_id": claim["claim_id"],
            "predicted_decision": result["decision"],
            "predicted_rule": ";".join(rules),
        })
    return predictions


def _accuracy(expected, predicted):
    if not expected:
        return 0.0
    return sum(a == b for a, b in zip(expected, predicted)) / len(expected)


def _metrics(expected, predicted):
    confusion = [[0 for _ in CLASSES] for _ in CLASSES]
    index = {label: i for i, label in enumerate(CLASSES)}
    for actual, guess in zip(expected, predicted):
        if actual not in index or guess not in index:
            raise EvaluationError("An expected or predicted decision is outside the fixed class list.")
        confusion[index[actual]][index[guess]] += 1
    per_class = {}
    for label, i in index.items():
        tp = confusion[i][i]
        fp = sum(confusion[row][i] for row in range(len(CLASSES))) - tp
        fn = sum(confusion[i]) - tp
        support = sum(confusion[i])
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1, "support": support}
    total = len(expected)
    macro = {metric: sum(per_class[label][metric] for label in CLASSES) / len(CLASSES)
             for metric in ("precision", "recall", "f1")}
    weighted = {metric: sum(per_class[label][metric] * per_class[label]["support"] for label in CLASSES) / total
                if total else 0.0 for metric in ("precision", "recall", "f1")}
    return {"count": total, "accuracy": _accuracy(expected, predicted), "per_class": per_class,
            "macro": macro, "weighted": weighted, "confusion_matrix_labels": list(CLASSES),
            "confusion_matrix": confusion}


def _join(labels, predictions, expected_size):
    label_ids = _unique((row.get("claim_id") for row in labels), "labels")
    prediction_ids = _unique((row.get("claim_id") for row in predictions), "predictions")
    if set(label_ids) != set(prediction_ids) or len(label_ids) != expected_size:
        raise EvaluationError(f"Expected {expected_size} matching label and prediction IDs.")
    labels_by_id = {row["claim_id"]: row for row in labels}
    predictions_by_id = {row["claim_id"]: row for row in predictions}
    joined = []
    for claim_id in label_ids:
        actual = labels_by_id[claim_id].get("decision", "").strip().upper()
        predicted = predictions_by_id[claim_id].get("predicted_decision", "").strip().upper()
        if actual not in CLASSES or predicted not in CLASSES:
            raise EvaluationError("Unknown decision label in evaluation inputs.")
        joined.append((claim_id, actual, predicted, predictions_by_id[claim_id].get("predicted_rule", "")))
    return joined


def run_development():
    claims, split_by_id = _load_claims_and_splits()
    development = [claim for claim in claims if split_by_id[claim["claim_id"]] == "development"]
    if len(development) != 70:
        raise EvaluationError("Synthetic development split must contain exactly 70 claims.")
    labels = _read_csv(DEV_LABELS)
    predictions = _predict(development)
    joined = _join(labels, predictions, 70)
    return _report("development", joined)


def write_frozen_test_predictions():
    """Generate predictions only; this code path does not open test labels."""
    claims, split_by_id = _load_claims_and_splits()
    test_claims = [claim for claim in claims if split_by_id[claim["claim_id"]] == "test"]
    if len(test_claims) != 30:
        raise EvaluationError("Synthetic frozen test split must contain exactly 30 claims.")
    predictions = _predict(test_claims)
    PREDICTIONS.parent.mkdir(parents=True, exist_ok=True)
    with PREDICTIONS.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=("claim_id", "predicted_decision", "predicted_rule"))
        writer.writeheader()
        writer.writerows(predictions)
    return predictions


def evaluate_frozen_test():
    """Final evaluation action: reads test labels only after prediction file exists."""
    if not PREDICTIONS.is_file():
        raise EvaluationError("Create frozen test predictions first with --freeze-test-predictions.")
    labels = _read_csv(TEST_LABELS)
    predictions = _read_csv(PREDICTIONS)
    joined = _join(labels, predictions, 30)
    dev_labels = _read_csv(DEV_LABELS)
    majority = Counter(row["decision"].strip().upper() for row in dev_labels).most_common(1)[0][0]
    return _report("final synthetic test", joined, baseline=majority)


def _report(name, joined, baseline=None):
    metrics = _metrics([row[1] for row in joined], [row[2] for row in joined])
    errors = [{"claim_id": claim_id, "expected": actual, "predicted": predicted,
               "predicted_rule": rule}
             for claim_id, actual, predicted, rule in joined if actual != predicted]
    result = {"dataset": name, **metrics, "errors": errors, "incorrect_predictions": len(errors)}
    if baseline is not None:
        result["baseline_decision_from_development_majority"] = baseline
        result["baseline_accuracy"] = _accuracy([row[1] for row in joined], [baseline] * len(joined))
    print(json.dumps(result, indent=2))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--development", action="store_true", help="evaluate the 70 development claims")
    action.add_argument("--freeze-test-predictions", action="store_true",
                        help="write the 30 test predictions without reading test labels")
    action.add_argument("--evaluate-frozen-test", action="store_true",
                        help="final evaluation; reads test labels only after predictions exist")
    args = parser.parse_args(argv)
    try:
        if args.development:
            run_development()
        elif args.freeze_test_predictions:
            predictions = write_frozen_test_predictions()
            print(f"Wrote {len(predictions)} predictions to {PREDICTIONS.relative_to(ROOT)} without opening test labels.")
        else:
            evaluate_frozen_test()
    except EvaluationError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("Synthetic evaluation failed; no database credentials were displayed.") from None


if __name__ == "__main__":
    main()
