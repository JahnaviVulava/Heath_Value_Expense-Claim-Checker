import pytest

from scripts import evaluate


def development_fixture():
    claims = [{"claim_id": f"D-{i:02d}", "employee_id": f"E-{i:02d}"} for i in range(70)]
    split_rows = ([{"claim_id": claim["claim_id"], "split": "development"} for claim in claims]
                  + [{"claim_id": "S-01", "split": "sealed_test"}])
    labels = [{"claim_id": claim["claim_id"], "decision": "APPROVE"} for claim in claims]
    predictions = [{"claim_id": claim["claim_id"], "decision": "APPROVE"} for claim in claims]
    return claims, split_rows, labels, predictions


def test_development_selection_excludes_sealed_split_ids():
    claims, split_rows, _, _ = development_fixture()

    selected = evaluate.select_development_claims(claims, split_rows)

    assert len(selected) == 70
    assert {claim["claim_id"] for claim in selected} == {f"D-{i:02d}" for i in range(70)}
    assert "S-01" not in {claim["claim_id"] for claim in selected}


@pytest.mark.parametrize("source", ["claims", "labels", "predictions"])
def test_unique_id_validation_rejects_duplicate_ids(source):
    claims, _, labels, predictions = development_fixture()
    if source == "claims":
        claims.append(dict(claims[0]))
        with pytest.raises(evaluate.EvaluationDataError, match="Duplicate claim IDs"):
            evaluate.join_evaluation_rows(claims, labels, predictions)
    elif source == "labels":
        labels.append(dict(labels[0]))
        with pytest.raises(evaluate.EvaluationDataError, match="Duplicate claim IDs"):
            evaluate.join_evaluation_rows(claims, labels, predictions)
    else:
        predictions.append(dict(predictions[0]))
        with pytest.raises(evaluate.EvaluationDataError, match="Duplicate claim IDs"):
            evaluate.join_evaluation_rows(claims, labels, predictions)


@pytest.mark.parametrize("source", ["labels", "predictions"])
def test_missing_and_unexpected_ids_fail_clearly(source):
    claims, _, labels, predictions = development_fixture()
    rows = labels if source == "labels" else predictions
    rows.pop()
    with pytest.raises(evaluate.EvaluationDataError, match="missing IDs"):
        evaluate.join_evaluation_rows(claims, labels, predictions)

    claims, _, labels, predictions = development_fixture()
    rows = labels if source == "labels" else predictions
    rows[0]["claim_id"] = "UNEXPECTED"
    with pytest.raises(evaluate.EvaluationDataError, match="unexpected IDs"):
        evaluate.join_evaluation_rows(claims, labels, predictions)


def test_split_selection_rejects_missing_or_unexpected_source_claim_ids():
    claims, split_rows, _, _ = development_fixture()
    with pytest.raises(evaluate.EvaluationDataError, match="source development claims.*missing IDs"):
        evaluate.select_development_claims(claims[:-1], split_rows)
    claims[0] = {"claim_id": "UNKNOWN"}
    with pytest.raises(evaluate.EvaluationDataError, match="absent from split manifest"):
        evaluate.select_development_claims(claims, split_rows)


def test_join_uses_claim_id_when_prediction_order_is_shuffled():
    claims, _, labels, predictions = development_fixture()
    labels[0]["decision"] = "APPROVE"
    predictions[0]["decision"] = "REJECT"
    predictions.reverse()

    joined = evaluate.join_evaluation_rows(claims, labels, predictions)

    first = next(row for row in joined if row["claim_id"] == "D-00")
    assert first["expected"] == "APPROVE"
    assert first["predicted"] == "REJECT"


def test_accuracy_class_metrics_averages_and_fixed_confusion_order():
    rows = [
        {"claim_id": "1", "expected": "APPROVE", "predicted": "APPROVE"},
        {"claim_id": "2", "expected": "APPROVE", "predicted": "REJECT"},
        {"claim_id": "3", "expected": "NEEDS_INFO", "predicted": "APPROVE"},
        {"claim_id": "4", "expected": "REJECT", "predicted": "REJECT"},
    ]

    metrics = evaluate.calculate_metrics(rows)

    assert metrics["accuracy"] == pytest.approx(0.5)
    assert metrics["confusion_matrix_labels"] == ["APPROVE", "NEEDS_INFO", "REJECT"]
    assert metrics["confusion_matrix"] == [[1, 0, 1], [1, 0, 0], [0, 0, 1]]
    assert metrics["per_class"]["APPROVE"] == {
        "precision": pytest.approx(0.5), "recall": pytest.approx(0.5),
        "f1": pytest.approx(0.5), "support": 2,
    }
    assert metrics["per_class"]["NEEDS_INFO"]["precision"] == 0.0
    assert metrics["per_class"]["NEEDS_INFO"]["recall"] == 0.0
    assert metrics["per_class"]["NEEDS_INFO"]["f1"] == 0.0
    assert metrics["per_class"]["NEEDS_INFO"]["support"] == 1
    assert metrics["macro_average"] == {
        "precision": pytest.approx(1 / 3), "recall": pytest.approx(0.5), "f1": pytest.approx(7 / 18),
    }
    assert metrics["weighted_average"] == {
        "precision": pytest.approx(0.375), "recall": pytest.approx(0.5), "f1": pytest.approx(5 / 12),
    }


def test_zero_denominators_return_zero_metrics():
    metrics = evaluate.calculate_metrics([
        {"claim_id": "1", "expected": "APPROVE", "predicted": "APPROVE"},
    ])

    assert metrics["per_class"]["NEEDS_INFO"] == {
        "precision": 0.0, "recall": 0.0, "f1": 0.0, "support": 0,
    }
    assert metrics["per_class"]["REJECT"] == {
        "precision": 0.0, "recall": 0.0, "f1": 0.0, "support": 0,
    }
    assert metrics["macro_average"]["precision"] == pytest.approx(1 / 3)


def test_error_analysis_includes_service_policy_details_and_count():
    rows = [{
        "claim_id": "D-17", "expected": "APPROVE", "predicted": "REJECT",
        "policy_issue_codes": ["Duplicate invoice"],
        "policy_references": ["B6 One reimbursement per invoice"],
        "service_explanation": "Invoice matches an earlier expense.",
    }]

    metrics = evaluate.calculate_metrics(rows)

    assert metrics["incorrect_count"] == 1
    assert metrics["errors"] == [{
        "claim_id": "D-17", "expected_decision": "APPROVE", "predicted_decision": "REJECT",
        "policy_issue_codes": ["Duplicate invoice"],
        "policy_references": ["B6 One reimbursement per invoice"],
        "explanation": "Expected APPROVE but the service predicted REJECT. Service explanation: Invoice matches an earlier expense.",
    }]
