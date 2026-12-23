-- Answers each digest gave about the terms queued for a follow-up search.
CREATE TABLE IF NOT EXISTS digest_answers (
    digest_id INTEGER PRIMARY KEY REFERENCES digests, body TEXT NOT NULL
)
