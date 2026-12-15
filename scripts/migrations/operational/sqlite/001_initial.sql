-- Operational claim storage. This schema is separate from benchmark tables.
CREATE TABLE app_schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE app_companies (
    company_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    currency_code TEXT NOT NULL DEFAULT 'INR',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE app_departments (
    department_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (company_id, name),
    UNIQUE (company_id, department_id),
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE RESTRICT
);

CREATE TABLE app_employees (
    employee_pk TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    department_id TEXT,
    grade TEXT NOT NULL DEFAULT 'standard',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (company_id, employee_id),
    UNIQUE (company_id, employee_pk),
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE RESTRICT,
    FOREIGN KEY (company_id, department_id)
        REFERENCES app_departments(company_id, department_id) ON DELETE RESTRICT
);

CREATE TABLE app_claims (
    claim_record_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    employee_pk TEXT,
    employee_id TEXT NOT NULL,
    department_id TEXT,
    client_claim_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    employee_grade TEXT,
    trip_purpose TEXT,
    travel_start TEXT,
    travel_end TEXT,
    vendor TEXT,
    bill_date TEXT,
    invoice_number TEXT,
    amount_paise INTEGER CHECK (amount_paise IS NULL OR amount_paise >= 0),
    category TEXT,
    workflow_status TEXT NOT NULL DEFAULT 'SUBMITTED'
        CHECK (workflow_status IN ('SUBMITTED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (company_id, idempotency_key),
    UNIQUE (company_id, client_claim_id),
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE RESTRICT,
    FOREIGN KEY (company_id, employee_pk)
        REFERENCES app_employees(company_id, employee_pk) ON DELETE RESTRICT,
    FOREIGN KEY (company_id, department_id)
        REFERENCES app_departments(company_id, department_id) ON DELETE RESTRICT
);

CREATE TABLE app_claim_decisions (
    decision_id TEXT PRIMARY KEY,
    claim_record_id TEXT NOT NULL UNIQUE,
    decision TEXT NOT NULL CHECK (decision IN ('APPROVE', 'REJECT', 'NEEDS_INFO')),
    explanation TEXT NOT NULL,
    detected_issues_json TEXT NOT NULL,
    policy_rules_json TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (claim_record_id) REFERENCES app_claims(claim_record_id) ON DELETE RESTRICT
);

CREATE TABLE app_receipts (
    receipt_id TEXT PRIMARY KEY,
    claim_record_id TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL CHECK (source_type IN ('text', 'referenced_text', 'none')),
    original_filename TEXT,
    content_type TEXT,
    receipt_text TEXT,
    text_sha256 TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (claim_record_id) REFERENCES app_claims(claim_record_id) ON DELETE RESTRICT
);

CREATE INDEX idx_app_departments_company ON app_departments(company_id, name);
CREATE INDEX idx_app_employees_company_department ON app_employees(company_id, department_id, employee_id);
CREATE INDEX idx_app_claims_company_created ON app_claims(company_id, created_at);
CREATE INDEX idx_app_claims_employee_created ON app_claims(company_id, employee_id, created_at);
CREATE INDEX idx_app_claims_department_created ON app_claims(company_id, department_id, created_at);
CREATE INDEX idx_app_claims_company_invoice ON app_claims(company_id, vendor, invoice_number);
CREATE INDEX idx_app_decisions_policy_decision ON app_claim_decisions(decision, created_at);
