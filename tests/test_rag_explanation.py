import numpy as np

from app.rag import explanation


CLAIM = {
    "claim_id": "CL-1", "decision": "NEEDS_INFO", "explanation": "Claim amount does not match receipt.",
    "detected_issues": ["Bill amount differs from claim."], "policy_rules": ["B4 Claim agrees with receipt"],
    "category": "meal", "amount_paise": 4320, "bill_date": "2026-05-02", "vendor": "Cafe",
    "invoice_number": "I-1", "receipt_text": "Total ₹43.20",
}
CHUNK = {"chunk_id": "chunk-a", "document_id": "doc-a", "source_name": "company-policy.txt",
         "section_heading": "Receipts", "page_number": 2, "text": "B4: Submitted claim amount must match the receipt.",
         "relevance_score": 0.91}


def draft(**changes):
    value = {
        "plain_language_explanation": "The saved result needs more information because the amount differs.",
        "applicable_sections": [{"chunk_id": "chunk-a", "summary": "Claim and receipt amounts must match."}],
        "findings": [{"rule_reference": "B4", "explanation": "The claim and receipt amounts differ."}],
        "missing_information": ["Correct or confirm the amount."],
        "corrective_actions": ["Review the receipt total."],
        "advisory_observations": ["Keep the itemized receipt."],
    }
    value.update(changes)
    return value


def prepare(monkeypatch, *, model_output=None, retrieval=None, model_error=None):
    monkeypatch.setattr(explanation, "AI_EXPLANATIONS_ENABLED", True)
    monkeypatch.setattr(explanation, "embed_query", lambda text, model: np.asarray([1.0], dtype="<f4").tobytes())
    monkeypatch.setattr(explanation, "retrieve", lambda *args, **kwargs: [CHUNK] if retrieval is None else retrieval)
    if model_error:
        def raise_error(**kwargs):
            raise RuntimeError("private local model details")
        monkeypatch.setattr(explanation, "generate_json", raise_error)
    else:
        monkeypatch.setattr(explanation, "generate_json", lambda **kwargs: model_output or draft())


def test_generated_explanation_cites_only_retrieved_chunks_and_keeps_decision(monkeypatch):
    prepare(monkeypatch)
    result = explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)
    assert result["deterministic_decision"] == "NEEDS_INFO"
    assert result["ai_status"] == "generated" and result["ai_generated"] is True
    assert result["applicable_sections"][0]["chunk_id"] == "chunk-a"
    assert result["sources"][0]["document_name"] == "company-policy.txt"
    assert result["detected_issues"] == CLAIM["detected_issues"]


def test_unretrieved_citation_or_unsupported_rule_falls_back(monkeypatch):
    prepare(monkeypatch, model_output=draft(applicable_sections=[{"chunk_id": "company-b-secret", "summary": "other"}]))
    result = explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)
    assert result["ai_status"] == "fallback" and result["ai_generated"] is False
    assert result["plain_language_explanation"] == CLAIM["explanation"]
    assert result["sources"][0]["document_name"] == "company-policy.txt"


def test_unknown_policy_code_is_rejected_and_model_failure_is_explicit(monkeypatch):
    prepare(monkeypatch, model_output=draft(findings=[{"rule_reference": "B8", "explanation": "Meal cap"}]))
    assert explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)["ai_status"] == "fallback"
    prepare(monkeypatch, model_error=True)
    result = explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)
    assert result["ai_status"] == "fallback"
    assert "private local model details" not in str(result)


def test_no_relevant_chunks_and_disabled_feature_are_explicit(monkeypatch):
    prepare(monkeypatch, retrieval=[])
    result = explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)
    assert result["ai_status"] == "unavailable" and result["sources"] == []
    monkeypatch.setattr(explanation, "AI_EXPLANATIONS_ENABLED", False)
    result = explanation.explain_claim(object(), backend="sqlite", company_id="company-a", claim=CLAIM)
    assert result["ai_status"] == "disabled" and result["ai_generated"] is False
