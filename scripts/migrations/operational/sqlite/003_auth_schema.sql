-- Authentication/RBAC groundwork. Tokens are stored only as hashes.
CREATE TABLE app_users (
    id TEXT PRIMARY KEY,
    normalized_email TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE app_user_memberships (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    employee_id TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, company_id),
    UNIQUE (company_id, employee_id),
    UNIQUE (id, user_id),
    UNIQUE (id, company_id),
    FOREIGN KEY (user_id) REFERENCES app_users(id) ON DELETE RESTRICT,
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE RESTRICT,
    FOREIGN KEY (company_id, employee_id)
        REFERENCES app_employees(company_id, employee_id) ON DELETE RESTRICT
);

CREATE TABLE app_membership_roles (
    id TEXT PRIMARY KEY,
    membership_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('EMPLOYEE', 'FINANCE', 'ADMIN')),
    assigned_at TEXT NOT NULL,
    assigned_by TEXT,
    UNIQUE (membership_id, role),
    FOREIGN KEY (membership_id, company_id)
        REFERENCES app_user_memberships(id, company_id) ON DELETE RESTRICT,
    FOREIGN KEY (assigned_by) REFERENCES app_users(id) ON DELETE RESTRICT
);

CREATE TABLE app_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    membership_id TEXT NOT NULL,
    session_token_hash TEXT NOT NULL UNIQUE,
    csrf_token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    idle_expires_at TEXT NOT NULL,
    absolute_expires_at TEXT NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY (membership_id, user_id)
        REFERENCES app_user_memberships(id, user_id) ON DELETE RESTRICT,
    CHECK (idle_expires_at <= absolute_expires_at)
);

CREATE TABLE app_login_attempts (
    id TEXT PRIMARY KEY,
    key_type TEXT NOT NULL CHECK (key_type IN ('account', 'source')),
    key_hash TEXT NOT NULL,
    failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count >= 0),
    window_started_at TEXT NOT NULL,
    blocked_until TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (key_type, key_hash)
);

CREATE TABLE app_password_setup_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    FOREIGN KEY (user_id) REFERENCES app_users(id) ON DELETE RESTRICT
);

CREATE TABLE app_audit_events (
    id TEXT PRIMARY KEY,
    company_id TEXT,
    actor_user_id TEXT,
    event_type TEXT NOT NULL,
    target_user_id TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (company_id) REFERENCES app_companies(company_id) ON DELETE RESTRICT,
    FOREIGN KEY (actor_user_id) REFERENCES app_users(id) ON DELETE RESTRICT,
    FOREIGN KEY (target_user_id) REFERENCES app_users(id) ON DELETE RESTRICT
);

CREATE INDEX idx_app_memberships_user_enabled ON app_user_memberships(user_id, is_enabled);
CREATE INDEX idx_app_memberships_company_enabled ON app_user_memberships(company_id, is_enabled);
CREATE INDEX idx_app_roles_company_role ON app_membership_roles(company_id, role);
CREATE INDEX idx_app_sessions_user_revoked ON app_sessions(user_id, revoked_at);
CREATE INDEX idx_app_sessions_membership ON app_sessions(membership_id);
CREATE INDEX idx_app_sessions_expiry ON app_sessions(idle_expires_at, absolute_expires_at);
CREATE INDEX idx_app_login_attempts_blocked ON app_login_attempts(blocked_until);
CREATE INDEX idx_app_setup_tokens_user_expiry ON app_password_setup_tokens(user_id, expires_at);
CREATE INDEX idx_app_audit_company_created ON app_audit_events(company_id, created_at);
CREATE INDEX idx_app_audit_actor_created ON app_audit_events(actor_user_id, created_at);
CREATE INDEX idx_app_audit_type_created ON app_audit_events(event_type, created_at);
