-- Topic blocks of each digest: this week's major events per followed topic.
CREATE TABLE IF NOT EXISTS digest_sections (
    digest_id INTEGER PRIMARY KEY REFERENCES digests, body TEXT NOT NULL
)
