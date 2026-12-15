"""Evaluate local semantic retrieval on a small synthetic policy corpus only."""

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_TIMEOUT_SECONDS, RAG_EMBEDDING_MODEL
from app.rag.documents import PolicySection, chunk_policy_sections
from app.rag.embeddings import embed_query, embed_texts
from app.rag.store import ingest_chunks, retrieve


POLICIES = {
    "company-alpha": {
        "meal-policy.txt": "Meals\nMeal expenses are limited to INR 1,200 per employee per calendar day. Keep the itemized receipt.",
        "receipt-policy.txt": "Receipts\nA readable itemized receipt showing the final payable amount is required.",
    },
    "company-beta": {
        "hotel-policy.txt": "Hotels\nHotel reimbursement is limited to INR 5,000 per night with an itemized invoice.",
    },
}
CASES = [
    {"company": "company-alpha", "query": "What is the per-day meal allowance?", "relevant": {"meal-policy.txt"}},
    {"company": "company-alpha", "query": "What receipt information must be supplied?", "relevant": {"receipt-policy.txt"}},
    {"company": "company-beta", "query": "What is the nightly hotel limit?", "relevant": {"hotel-policy.txt"}},
]


def precision_recall_at_k(relevant: set[str], retrieved: list[str], k: int) -> tuple[float, float]:
    selected = retrieved[:k]
    precision = len(relevant.intersection(selected)) / k if k else 0.0
    recall = len(relevant.intersection(selected)) / len(relevant) if relevant else 0.0
    return precision, recall


def build_fixture():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("CREATE TABLE app_companies(company_id TEXT PRIMARY KEY)")
    connection.executemany("INSERT INTO app_companies(company_id) VALUES (?)", [(company,) for company in POLICIES])
    connection.executescript((ROOT / "scripts/migrations/operational/sqlite/006_policy_rag.sql").read_text(encoding="utf-8"))
    for company, documents in POLICIES.items():
        for name, text in documents.items():
            chunks = chunk_policy_sections([PolicySection(text)])
            vectors = embed_texts([chunk.text for chunk in chunks], RAG_EMBEDDING_MODEL)
            ingest_chunks(connection, backend="sqlite", company_id=company, source_name=name, source_type="txt",
                          content=text.encode(), embedding_model=RAG_EMBEDDING_MODEL, chunks=chunks, vectors=vectors)
    return connection


def run(include_llm: bool = False) -> dict:
    connection = build_fixture()
    precision_values = []
    recall_values = []
    leaks = 0
    for case in CASES:
        results = retrieve(connection, backend="sqlite", company_id=case["company"],
                           query_vector=embed_query(case["query"], RAG_EMBEDDING_MODEL),
                           embedding_model=RAG_EMBEDDING_MODEL, top_k=5, min_score=-1.0)
        names = [item["source_name"] for item in results]
        precision, recall = precision_recall_at_k(case["relevant"], names, 5)
        precision_values.append(precision)
        recall_values.append(recall)
        foreign_names = {name for company, docs in POLICIES.items() if company != case["company"] for name in docs}
        leaks += sum(name in foreign_names for name in names)

    report = {
        "dataset": "synthetic policy documents and synthetic queries; no claims or benchmark data",
        "queries": len(CASES),
        "precision_at_5": sum(precision_values) / len(precision_values),
        "recall_at_5": sum(recall_values) / len(recall_values),
        "cross_company_retrieval_leaks": leaks,
        "embedding_model": RAG_EMBEDDING_MODEL,
    }
    if include_llm:
        from app.rag import explanation
        explanation.AI_EXPLANATIONS_ENABLED = True
        outcomes = []
        citations_valid = []
        rules_valid = []
        for case in CASES:
            claim = {
                "claim_id": "SYNTHETIC-1", "decision": "NEEDS_INFO", "explanation": "Synthetic receipt needs clarification.",
                "detected_issues": ["Synthetic missing receipt detail."], "policy_rules": ["B3 Receipt required"],
                "category": "meal", "amount_paise": 50000, "bill_date": "2026-06-01", "vendor": "Example Vendor",
                "invoice_number": "SYN-1", "receipt_text": "SYNTHETIC RECEIPT TEXT",
            }
            result = explanation.explain_claim(connection, backend="sqlite", company_id=case["company"], claim=claim)
            outcomes.append(result["ai_status"] == "generated")
            source_ids = {item["chunk_id"] for item in result["sources"]}
            citations_valid.append(all(item["chunk_id"] in source_ids for item in result["applicable_sections"]))
            rules_valid.append(all(item["rule_reference"] in {"B3"} for item in result["findings"]))
        report.update({
            "llm_generated_cases": sum(outcomes),
            "llm_cases": len(outcomes),
            "citation_validity_rate": sum(citations_valid) / len(citations_valid),
            "deterministic_rule_reference_validity_rate": sum(rules_valid) / len(rules_valid),
            "semantic_unsupported_statement_rate": "requires manual blinded review; not inferred from JSON validity",
            "ollama_model": OLLAMA_MODEL,
            "ollama_endpoint": OLLAMA_BASE_URL,
            "timeout_seconds": OLLAMA_TIMEOUT_SECONDS,
        })
    connection.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-llm", action="store_true", help="Also call configured local Ollama with synthetic cases.")
    args = parser.parse_args()
    try:
        report = run(args.include_llm)
    except Exception as error:
        # Do not echo database or endpoint diagnostics.
        print(f"Evaluation unavailable: {type(error).__name__}. Install/configure local AI components first.")
        return 2
    for key, value in report.items():
        print(f"{key}: {value}")
    print("Metrics are a small synthetic smoke evaluation, not a claim-accuracy result.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
