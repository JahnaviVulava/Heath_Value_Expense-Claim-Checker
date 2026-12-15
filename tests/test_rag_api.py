from contextlib import nullcontext
from types import SimpleNamespace

from app import main


def test_ai_explanation_uses_authenticated_company_and_employee_scope(monkeypatch):
    principal = SimpleNamespace(company_id="company-a", employee_id="employee-a", roles=frozenset({"EMPLOYEE"}))
    calls = {}
    monkeypatch.setattr(main.authorization, "require_reader", lambda request: principal)
    monkeypatch.setattr(main.claim_repository, "get_claim", lambda company, claim, employee: calls.update(scope=(company, claim, employee)) or {
        "claim_id": claim, "decision": "APPROVE", "explanation": "Saved", "detected_issues": [], "policy_rules": []
    })
    monkeypatch.setattr(main, "operational_connection", lambda: nullcontext(object()))
    monkeypatch.setattr(main, "explain_claim", lambda connection, **kwargs: calls.update(ai_scope=kwargs["company_id"]) or {"result": "ok"})
    result = main.get_claim_ai_explanation_endpoint("claim-1", object())
    assert result == {"result": "ok"}
    assert calls["scope"] == ("company-a", "claim-1", "employee-a")
    assert calls["ai_scope"] == "company-a"


def test_finance_scope_is_company_limited_and_repository_miss_is_not_explained(monkeypatch):
    principal = SimpleNamespace(company_id="company-b", employee_id=None, roles=frozenset({"FINANCE"}))
    calls = []
    monkeypatch.setattr(main.authorization, "require_reader", lambda request: principal)
    monkeypatch.setattr(main.claim_repository, "get_claim", lambda company, claim, employee: calls.append((company, claim, employee)) or None)
    monkeypatch.setattr(main, "explain_claim", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not generate")))
    from fastapi import HTTPException
    try:
        main.get_claim_ai_explanation_endpoint("unknown", object())
    except HTTPException as error:
        assert error.status_code == 404
    else:
        raise AssertionError("expected company-scoped claim miss")
    assert calls == [("company-b", "unknown", None)]
