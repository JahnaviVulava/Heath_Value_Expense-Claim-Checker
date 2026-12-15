"""Operator-only company-scoped policy document ingestion and maintenance."""

import argparse
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import APP_DATABASE_BACKEND, APP_DATABASE_PATH, RAG_EMBEDDING_MODEL
from app.operational_db import operational_connection, verify_sqlite_operational_path
from app.rag.documents import chunk_policy_sections, extract_policy_document
from app.rag.embeddings import embed_texts
from app.rag.store import delete_document, ingest_chunks, list_documents


def _confirm_target(connection, supplied: str) -> str:
    if APP_DATABASE_BACKEND == "sqlite":
        expected = str(verify_sqlite_operational_path(APP_DATABASE_PATH))
    else:
        row = connection.execute("SELECT current_database() AS database_name").fetchone()
        expected = row["database_name"] if row else None
    if not expected or supplied != expected:
        raise ValueError("--confirm-target must exactly match the verified operational database.")
    return expected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("ingest", "list", "delete"):
        item = commands.add_parser(command)
        item.add_argument("--company-id", required=True)
        item.add_argument("--confirm-target", required=True)
    commands.choices["ingest"].add_argument("--file", required=True, type=Path)
    commands.choices["delete"].add_argument("--document-id", required=True)
    args = parser.parse_args()
    try:
        if args.command == "ingest":
            content = args.file.read_bytes()
            content_hash = hashlib.sha256(content).hexdigest()
            source_name, source_type, sections = extract_policy_document(args.file)
            if hashlib.sha256(args.file.read_bytes()).hexdigest() != content_hash:
                raise ValueError("The policy file changed during ingestion; retry with a stable file.")
            chunks = chunk_policy_sections(sections)
            vectors = embed_texts([chunk.text for chunk in chunks], RAG_EMBEDDING_MODEL)
            with operational_connection(write=True) as connection:
                _confirm_target(connection, args.confirm_target)
                if not connection.execute("SELECT 1 FROM app_companies WHERE company_id=?" if APP_DATABASE_BACKEND == "sqlite" else "SELECT 1 FROM app_companies WHERE company_id=%s", (args.company_id,)).fetchone():
                    raise ValueError("The company is not provisioned in operational storage.")
                result = ingest_chunks(connection, backend=APP_DATABASE_BACKEND, company_id=args.company_id,
                                       source_name=source_name, source_type=source_type, content=content,
                                       embedding_model=RAG_EMBEDDING_MODEL, chunks=chunks, vectors=vectors)
            print(f"Policy ingestion {result['status']}; chunks={result['chunks']}; company={args.company_id}.")
        elif args.command == "list":
            with operational_connection() as connection:
                _confirm_target(connection, args.confirm_target)
                rows = list_documents(connection, backend=APP_DATABASE_BACKEND, company_id=args.company_id)
            if not rows:
                print("No policy documents are indexed for this company.")
            for row in rows:
                print(f"{row['document_id']}\t{row['source_name']}\t{row['source_type']}\tchunks={row['chunk_count']}\tsha256={row['content_sha256']}")
        else:
            with operational_connection(write=True) as connection:
                _confirm_target(connection, args.confirm_target)
                deleted = delete_document(connection, backend=APP_DATABASE_BACKEND,
                                          company_id=args.company_id, document_id=args.document_id)
            print("Policy document deleted." if deleted else "Policy document not found for this company.")
    except Exception:
        raise SystemExit("Policy document operation failed; database and document diagnostics were suppressed.") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
