-- Store attempted call time only, never prompts, responses, files or identity.
CREATE TABLE IF NOT EXISTS openrouter_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS openrouter_attempt_time ON openrouter_attempts(attempted_at);
