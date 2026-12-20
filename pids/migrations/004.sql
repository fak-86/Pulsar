-- Follow-up searches the user queued from an empty library search.
CREATE TABLE IF NOT EXISTS watches (
    id INTEGER PRIMARY KEY, term TEXT NOT NULL UNIQUE COLLATE NOCASE, created TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', runs INTEGER NOT NULL DEFAULT 0,
    last_run TEXT, found INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT ''
)
