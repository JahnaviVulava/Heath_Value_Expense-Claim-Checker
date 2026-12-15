-- Associate activation secrets with their exact membership and guard the one-time administrator bootstrap.
ALTER TABLE app_password_setup_tokens
    ADD COLUMN membership_id TEXT REFERENCES app_user_memberships(id) ON DELETE RESTRICT;

CREATE INDEX idx_app_setup_tokens_membership_expiry
    ON app_password_setup_tokens(membership_id, expires_at);

CREATE TABLE app_admin_bootstrap (
    bootstrap_key TEXT PRIMARY KEY CHECK (bootstrap_key = 'initial_admin'),
    user_id TEXT NOT NULL UNIQUE REFERENCES app_users(id) ON DELETE RESTRICT,
    membership_id TEXT NOT NULL UNIQUE,
    completed_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (membership_id, user_id)
        REFERENCES app_user_memberships(id, user_id) ON DELETE RESTRICT
);
