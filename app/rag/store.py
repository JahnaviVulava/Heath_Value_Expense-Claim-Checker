"""Persistent policy chunk store and company-filtered exact cosine retrieval."""

from datetime import datetime, timezone
import hashlib
import uuid

from app.rag.documents import PolicyChunk


def _placeholder(backend: str) -> str:
    return "%s" if backend == "postgresql" else "?"


def ingest_chunks(connection, *, backend: str, company_id: str, source_name: str, source_type: str,
                  content: bytes, embedding_model: str, chunks: list[PolicyChunk], vectors: list[bytes]) -> dict:
    if not company_id.strip() or not source_name.strip():
        raise ValueError("Company and source name are required.")
    if len(chunks) != len(vectors) or not chunks:
        raise ValueError("Policy chunks and embeddings must be non-empty and have matching lengths.")
    content_hash = hashlib.sha256(content).hexdigest()
    p = _placeholder(backend)
    old = connection.execute(
        f"SELECT document_id, content_sha256, embedding_model FROM app_policy_documents WHERE company_id={p} AND source_name={p}",
        (company_id, source_name),
    ).fetchone()
    if old and old["content_sha256"] == content_hash and old["embedding_model"] == embedding_model:
        return {"status": "unchanged", "document_id": old["document_id"], "chunks": 0}

    now = datetime.now(timezone.utc)
    document_id = old["document_id"] if old else str(uuid.uuid4())
    if old:
        connection.execute(f"DELETE FROM app_policy_chunks WHERE company_id={p} AND document_id={p}", (company_id, document_id))
        connection.execute(
            f"UPDATE app_policy_documents SET source_type={p}, content_sha256={p}, embedding_model={p}, updated_at={p} WHERE company_id={p} AND document_id={p}",
            (source_type, content_hash, embedding_model, now, company_id, document_id),
        )
    else:
        connection.execute(
            f"INSERT INTO app_policy_documents(document_id, company_id, source_name, source_type, content_sha256, embedding_model, created_at, updated_at) VALUES ({p},{p},{p},{p},{p},{p},{p},{p})",
            (document_id, company_id, source_name, source_type, content_hash, embedding_model, now, now),
        )
    for chunk, vector in zip(chunks, vectors, strict=True):
        connection.execute(
            f"INSERT INTO app_policy_chunks(chunk_id, company_id, document_id, ordinal, section_heading, page_number, chunk_text, embedding, created_at) VALUES ({p},{p},{p},{p},{p},{p},{p},{p},{p})",
            (str(uuid.uuid4()), company_id, document_id, chunk.ordinal, chunk.heading, chunk.page_number,
             chunk.text, vector, now),
        )
    return {"status": "updated" if old else "inserted", "document_id": document_id, "chunks": len(chunks)}


def list_documents(connection, *, backend: str, company_id: str) -> list[dict]:
    p = _placeholder(backend)
    rows = connection.execute(
        f"SELECT d.document_id, d.source_name, d.source_type, d.content_sha256, d.embedding_model, d.created_at, d.updated_at, COUNT(c.chunk_id) AS chunk_count FROM app_policy_documents d LEFT JOIN app_policy_chunks c ON c.company_id=d.company_id AND c.document_id=d.document_id WHERE d.company_id={p} GROUP BY d.document_id, d.source_name, d.source_type, d.content_sha256, d.embedding_model, d.created_at, d.updated_at ORDER BY d.source_name",
        (company_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def delete_document(connection, *, backend: str, company_id: str, document_id: str) -> bool:
    p = _placeholder(backend)
    cursor = connection.execute(
        f"DELETE FROM app_policy_documents WHERE company_id={p} AND document_id={p}",
        (company_id, document_id),
    )
    return cursor.rowcount > 0


def retrieve(connection, *, backend: str, company_id: str, query_vector: bytes, embedding_model: str,
             top_k: int = 5, min_score: float = 0.18) -> list[dict]:
    """Retrieve only the authenticated company's chunks, then exact-score normalized vectors."""
    if top_k < 1 or top_k > 20 or not -1 <= min_score <= 1:
        raise ValueError("Invalid retrieval limits.")
    try:
        import numpy as np
    except ImportError:
        raise RuntimeError("Policy retrieval requires NumPy.") from None
    p = _placeholder(backend)
    rows = connection.execute(
        f"SELECT c.chunk_id, c.document_id, d.source_name, c.section_heading, c.page_number, c.chunk_text, c.embedding FROM app_policy_chunks c JOIN app_policy_documents d ON d.company_id=c.company_id AND d.document_id=c.document_id WHERE c.company_id={p} AND d.company_id={p} AND d.embedding_model={p} ORDER BY c.document_id, c.ordinal",
        (company_id, company_id, embedding_model),
    ).fetchall()
    query = np.frombuffer(query_vector, dtype="<f4")
    if query.ndim != 1 or not query.size or not np.isfinite(query).all():
        raise ValueError("Query embedding is invalid.")
    matches = []
    for row in rows:
        raw = row["embedding"]
        vector = np.frombuffer(bytes(raw), dtype="<f4")
        if vector.shape != query.shape or not np.isfinite(vector).all():
            continue
        score = float(np.dot(query, vector))
        if score < min_score:
            continue
        matches.append({"chunk_id": row["chunk_id"], "document_id": row["document_id"],
                        "source_name": row["source_name"], "section_heading": row["section_heading"],
                        "page_number": row["page_number"], "text": row["chunk_text"],
                        "relevance_score": score})
    return sorted(matches, key=lambda item: (-item["relevance_score"], item["chunk_id"]))[:top_k]
