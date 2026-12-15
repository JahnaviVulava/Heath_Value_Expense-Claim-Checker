"""Orchestration for authenticated operational claim submissions."""

from datetime import datetime, timezone

from app import claim_repository
from app.service import evaluate_operational_claim


def submit_claim(data: dict, idempotency_key: str | None = None, *, auth_context=None) -> dict:
    """Evaluate once and persist a claim plus its original decision atomically."""
    company_id = data["company_id"]
    client_claim_id = data["claim_id"]
    key = idempotency_key or client_claim_id
    request_hash = claim_repository.canonical_request_hash(data)

    # Authenticated submissions must perform the idempotency check only after
    # authorization has been revalidated inside the write transaction.
    if auth_context is None:
        existing = claim_repository.find_existing_submission(
            company_id, key, client_claim_id, request_hash
        )
        if existing is not None:
            return existing

    evaluation_payload = {key: value for key, value in data.items() if key != "company_id"}
    # This is server-derived and deliberately excluded from the idempotency
    # request hash; the existing created_at column records submission time.
    evaluation_payload["_submission_date"] = datetime.now(timezone.utc).date().isoformat()
    return claim_repository.persist_submission(
        data, key, request_hash,
        lambda duplicate, meals: evaluate_operational_claim(evaluation_payload, duplicate, meals),
        auth_context=auth_context,
    )
