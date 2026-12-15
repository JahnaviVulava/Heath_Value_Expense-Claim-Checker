-- Company-scoped local policy corpus and semantic embeddings.
CREATE TABLE app_policy_documents (
    document_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('pdf', 'txt', 'docx')),
    content_sha256 TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (company_id, document_id),
    UNIQUE (company_id, source_name),
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE CASCADE
);

CREATE TABLE app_policy_chunks (
    chunk_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    section_heading TEXT,
    page_number INTEGER CHECK (page_number IS NULL OR page_number > 0),
    chunk_text TEXT NOT NULL,
    embedding BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (document_id, ordinal),
    FOREIGN KEY (company_id, document_id)
        REFERENCES app_policy_documents(company_id, document_id) ON DELETE CASCADE
);

CREATE INDEX idx_policy_documents_company ON app_policy_documents(company_id, source_name);
CREATE INDEX idx_policy_chunks_company_document ON app_policy_chunks(company_id, document_id, ordinal);
