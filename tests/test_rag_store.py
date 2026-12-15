from pathlib import Path
import sqlite3

from app.rag.documents import PolicyChunk
from app.rag.store import delete_document, ingest_chunks, list_documents, retrieve


ROOT = Path(__file__).resolve().parents[1]


def database():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("CREATE TABLE app_companies(company_id TEXT PRIMARY KEY)")
    connection.executemany("INSERT INTO app_companies(company_id) VALUES (?)", [("company-a",), ("company-b",)])
    migration = ROOT / "scripts/migrations/operational/sqlite/006_policy_rag.sql"
    connection.executescript(migration.read_text(encoding="utf-8"))
    return connection


def test_ingest_updates_idempotently_and_reindexes_changed_document():
    connection = database()
    chunk = PolicyChunk(0, "Meal cap 1200", "Meals", 1)
    args = dict(backend="sqlite", company_id="company-a", source_name="policy.txt", source_type="txt",
                content=b"v1", embedding_model="model-a", chunks=[chunk])
    # Embeddings are exact float32 byte vectors in production.
    import numpy as np
    args["vectors"] = [np.asarray([1.0, 0.0], dtype="<f4").tobytes()]
    first = ingest_chunks(connection, **args)
    repeated = ingest_chunks(connection, **args)
    assert first["status"] == "inserted" and first["chunks"] == 1
    assert repeated == {"status": "unchanged", "document_id": first["document_id"], "chunks": 0}
    args["content"] = b"v2"
    args["chunks"] = [PolicyChunk(0, "Meal cap changed", "Meals", 2)]
    changed = ingest_chunks(connection, **args)
    assert changed["status"] == "updated" and changed["document_id"] == first["document_id"]
    assert len(list_documents(connection, backend="sqlite", company_id="company-a")) == 1
    assert connection.execute("SELECT COUNT(*) FROM app_policy_chunks WHERE company_id='company-a'").fetchone()[0] == 1


def test_retrieval_is_company_scoped_and_returns_relevance_scores():
    import numpy as np
    connection = database()
    one = PolicyChunk(0, "Meal allowance cap is 1200 per day", "Meals", 1)
    two = PolicyChunk(0, "Hotel limit is 5000 per night", "Hotels", 4)
    ingest_chunks(connection, backend="sqlite", company_id="company-a", source_name="a.txt", source_type="txt",
                  content=b"a", embedding_model="model-a", chunks=[one], vectors=[np.asarray([1.0, 0.0], dtype="<f4").tobytes()])
    ingest_chunks(connection, backend="sqlite", company_id="company-b", source_name="b.txt", source_type="txt",
                  content=b"b", embedding_model="model-a", chunks=[two], vectors=[np.asarray([0.0, 1.0], dtype="<f4").tobytes()])
    matches = retrieve(connection, backend="sqlite", company_id="company-a",
                        query_vector=np.asarray([1.0, 0.0], dtype="<f4").tobytes(), embedding_model="model-a")
    assert len(matches) == 1
    assert matches[0]["source_name"] == "a.txt" and matches[0]["relevance_score"] == 1.0
    assert all("b.txt" != item["source_name"] for item in matches)
    assert retrieve(connection, backend="sqlite", company_id="company-a",
                    query_vector=np.asarray([1.0, 0.0], dtype="<f4").tobytes(), embedding_model="missing-model") == []


def test_document_deletion_is_company_scoped_and_cascades_chunks():
    import numpy as np
    connection = database()
    item = ingest_chunks(connection, backend="sqlite", company_id="company-a", source_name="a.txt", source_type="txt",
                         content=b"a", embedding_model="m", chunks=[PolicyChunk(0, "text", None, None)],
                         vectors=[np.asarray([1.0], dtype="<f4").tobytes()])
    assert delete_document(connection, backend="sqlite", company_id="company-b", document_id=item["document_id"]) is False
    assert delete_document(connection, backend="sqlite", company_id="company-a", document_id=item["document_id"]) is True
    assert connection.execute("SELECT COUNT(*) FROM app_policy_chunks").fetchone()[0] == 0


def test_postgresql_migration_uses_bytea_and_same_tenant_foreign_key():
    sql = (ROOT / "scripts/migrations/operational/postgresql/006_policy_rag.sql").read_text(encoding="utf-8")
    assert "embedding BYTEA NOT NULL" in sql
    assert "FOREIGN KEY (company_id, document_id)" in sql
    assert "REFERENCES app_policy_documents(company_id, document_id) ON DELETE CASCADE" in sql
    assert "idx_policy_chunks_company_document" in sql
