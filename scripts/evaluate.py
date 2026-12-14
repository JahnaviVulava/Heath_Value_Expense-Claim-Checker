"""Evaluate actual service decisions on the fixed development split only."""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.service import evaluate_claim

SPLIT_PATH = ROOT / "data" / "splits" / "claim_splits.csv"
LABEL_PATH = ROOT / "data" / "labels" / "development_labels.csv"
CLAIMS_PATH = ROOT / "data" / "claims" / "claims.json"
CLASS_ORDER = ("APPROVE", "NEEDS_INFO", "REJECT")
EXPECTED_DEVELOPMENT_SIZE = 70


class EvaluationDataError(ValueError):
    """Raised when evaluation inputs do not form an exact development set."""


def _unique_ids(ids, source):
    values = [str(value) for value in ids]
    seen = set()
    duplicates = []
    for value in values:
        if value in seen and value not in duplicates:
            duplicates.append(value)
        seen.add(value)
    if duplicates:
        raise EvaluationDataError(f"Duplicate claim IDs in {source}: {sorted(duplicates)}")
    return set(values)


def _require_exact_ids(expected_ids, observed_ids, source):
    expected = set(expected_ids)
    observed = _unique_ids(observed_ids, source)
    missing = sorted(expected - observed)
    unexpected = sorted(observed - expected)
    if missing or unexpected:
        parts = []
        if missing:
            parts.append(f"missing IDs: {missing}")
        if unexpected:
            parts.append(f"unexpected IDs: {unexpected}")
        raise EvaluationDataError(f"{source} does not match the development IDs ({'; '.join(parts)})")
    return observed


def select_development_claims(claims, split_rows):
    """Select claims only for IDs explicitly marked development in the manifest."""
    dev_split_ids = [row["claim_id"] for row in split_rows if row.get("split", "").strip().lower() == "development"]
    dev_ids = _unique_ids(dev_split_ids, "development split manifest")
    if len(dev_ids) != EXPECTED_DEVELOPMENT_SIZE:
        raise EvaluationDataError(
            f"Expected exactly {EXPECTED_DEVELOPMENT_SIZE} development IDs in split manifest; found {len(dev_ids)}"
        )
    claim_ids = [str(claim.get("claim_id", "")) for claim in claims]
    _unique_ids(claim_ids, "source claims")
    by_id = {str(claim["claim_id"]): claim for claim in claims if claim.get("claim_id") is not None}
    manifest_ids = _unique_ids((row["claim_id"] for row in split_rows), "split manifest")
    unexpected = sorted(set(by_id) - manifest_ids)
    if unexpected:
        raise EvaluationDataError(f"Source claims have IDs absent from split manifest: {unexpected}")
    _require_exact_ids(dev_ids, (claim_id for claim_id in dev_ids if claim_id in by_id), "source development claims")
    return [by_id[claim_id] for claim_id in sorted(dev_ids)]


def join_evaluation_rows(development_claims, labels, predictions):
    """Strictly join labels and service predictions to development claims by ID."""
    development_ids = _unique_ids((claim["claim_id"] for claim in development_claims), "development claims")
    if len(development_ids) != EXPECTED_DEVELOPMENT_SIZE:
        raise EvaluationDataError(f"Expected {EXPECTED_DEVELOPMENT_SIZE} development claims; found {len(development_ids)}")
    label_ids = _require_exact_ids(development_ids, (row.get("claim_id", "") for row in labels), "development labels")
    prediction_ids = _require_exact_ids(development_ids, (row.get("claim_id", "") for row in predictions), "service predictions")
    if label_ids != prediction_ids:
        raise EvaluationDataError("Development label and prediction IDs do not match")

    labels_by_id = {str(row["claim_id"]): row for row in labels}
    predictions_by_id = {str(row["claim_id"]): row for row in predictions}
    joined = []
    for claim in development_claims:
        claim_id = str(claim["claim_id"])
        expected = labels_by_id[claim_id].get("decision", "").strip().upper()
        predicted = predictions_by_id[claim_id].get("decision", "").strip().upper()
        if expected not in CLASS_ORDER:
            raise EvaluationDataError(f"Unknown expected decision for {claim_id}: {expected!r}")
        if predicted not in CLASS_ORDER:
            raise EvaluationDataError(f"Unknown service decision for {claim_id}: {predicted!r}")
        prediction = predictions_by_id[claim_id]
        joined.append({
            "claim_id": claim_id,
            "expected": expected,
            "predicted": predicted,
            "policy_issue_codes": prediction.get("detected_issues", []),
            "policy_references": prediction.get("policy_rules", []),
            "service_explanation": prediction.get("explanation", ""),
        })
    return joined


def calculate_metrics(rows):
    """Calculate fixed-order classification metrics without third-party packages."""
    if not rows:
        raise EvaluationDataError("Cannot calculate metrics for an empty evaluation set")
    matrix = [[0 for _ in CLASS_ORDER] for _ in CLASS_ORDER]
    class_index = {label: index for index, label in enumerate(CLASS_ORDER)}
    for row in rows:
        actual, predicted = row["expected"], row["predicted"]
        if actual not in class_index or predicted not in class_index:
            raise EvaluationDataError(f"Unknown decision in metric rows: {actual!r}, {predicted!r}")
        matrix[class_index[actual]][class_index[predicted]] += 1

    per_class = {}
    for index, label in enumerate(CLASS_ORDER):
        tp = matrix[index][index]
        support = sum(matrix[index])
        predicted_count = sum(matrix[row][index] for row in range(len(CLASS_ORDER)))
        precision = tp / predicted_count if predicted_count else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1, "support": support}

    count = len(rows)
    accuracy = sum(matrix[i][i] for i in range(len(CLASS_ORDER))) / count
    macro = {
        metric: sum(per_class[label][metric] for label in CLASS_ORDER) / len(CLASS_ORDER)
        for metric in ("precision", "recall", "f1")
    }
    weighted = {
        metric: sum(per_class[label][metric] * per_class[label]["support"] for label in CLASS_ORDER) / count
        for metric in ("precision", "recall", "f1")
    }
    errors = [
        {
            "claim_id": row["claim_id"],
            "expected_decision": row["expected"],
            "predicted_decision": row["predicted"],
            "policy_issue_codes": row.get("policy_issue_codes", []),
            "policy_references": row.get("policy_references", []),
            "explanation": (
                f"Expected {row['expected']} but the service predicted {row['predicted']}. "
                f"Service explanation: {row.get('service_explanation') or 'No explanation returned.'}"
            ),
        }
        for row in rows if row["expected"] != row["predicted"]
    ]
    return {
        "count": count,
        "accuracy": accuracy,
        "per_class": per_class,
        "macro_average": macro,
        "weighted_average": weighted,
        "confusion_matrix_labels": list(CLASS_ORDER),
        "confusion_matrix": matrix,
        "errors": errors,
        "incorrect_count": len(errors),
    }


def load_development_inputs():
    with SPLIT_PATH.open(encoding="utf-8", newline="") as handle:
        split_rows = list(csv.DictReader(handle))
    with LABEL_PATH.open(encoding="utf-8", newline="") as handle:
        labels = list(csv.DictReader(handle))
    claims = json.loads(CLAIMS_PATH.read_text(encoding="utf-8"))
    development_claims = select_development_claims(claims, split_rows)
    return development_claims, labels


def run_evaluation(predictor=evaluate_claim):
    development_claims, labels = load_development_inputs()
    # Labels are deliberately not passed to the service or used to construct inputs.
    predictions = [predictor(claim) for claim in development_claims]
    joined = join_evaluation_rows(development_claims, labels, predictions)
    return joined, calculate_metrics(joined)


def format_report(metrics):
    lines = [
        "Expense Claim Checker — Development Evaluation",
        f"Dataset: {metrics['count']}-claim development split",
        f"Overall accuracy: {metrics['accuracy']:.4f}",
        "",
        "Per-class metrics (fixed order)",
        "Decision      Precision  Recall  F1-score  Support",
    ]
    for label in CLASS_ORDER:
        value = metrics["per_class"][label]
        lines.append(
            f"{label:<13} {value['precision']:>9.4f}  {value['recall']:>6.4f}  "
            f"{value['f1']:>8.4f}  {value['support']:>7}"
        )
    for heading, key in (("Macro average", "macro_average"), ("Weighted average", "weighted_average")):
        value = metrics[key]
        lines.extend(["", f"{heading}: precision={value['precision']:.4f}, recall={value['recall']:.4f}, f1={value['f1']:.4f}"])
    lines.extend(["", "Confusion matrix (rows=expected, columns=predicted)", "               " + "  ".join(CLASS_ORDER)])
    for label, row in zip(CLASS_ORDER, metrics["confusion_matrix"]):
        lines.append(f"{label:<13} " + "  ".join(f"{value:>7}" for value in row))
    lines.extend(["", f"Incorrect predictions: {metrics['incorrect_count']}"])
    if metrics["errors"]:
        lines.append("Error analysis:")
        lines.append(json.dumps(metrics["errors"], ensure_ascii=False, indent=2))
    else:
        lines.append("Error analysis: none")
    return "\n".join(lines)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args:
        raise SystemExit("Usage: python scripts/evaluate.py (uses the fixed development split only)")
    _, metrics = run_evaluation()
    print(format_report(metrics))
    return metrics


if __name__ == "__main__":
    main()
