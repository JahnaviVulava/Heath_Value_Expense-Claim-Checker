-- Supports bounded deletion of expired HMAC-only login throttle records.
CREATE INDEX idx_app_login_attempts_updated ON app_login_attempts(updated_at);
