CREATE TABLE configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section TEXT NOT NULL CHECK(section IN ('topics','projects','sources')),
    name TEXT NOT NULL COLLATE NOCASE,
    body TEXT NOT NULL,
    UNIQUE(section,name)
);
CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE health (
    id INTEGER PRIMARY KEY REFERENCES configs ON DELETE CASCADE,
    last_attempt TEXT, last_success TEXT, error TEXT NOT NULL DEFAULT '', count INTEGER DEFAULT 0
);
CREATE TABLE items (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
    feedback TEXT NOT NULL DEFAULT '{}', rated_at TEXT
);
CREATE TABLE events (
    id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items,
    source TEXT NOT NULL, kind TEXT NOT NULL, event_type TEXT NOT NULL, version TEXT NOT NULL,
    published TEXT, collected TEXT NOT NULL, body TEXT NOT NULL, analysis TEXT,
    UNIQUE(item_id,event_type,version)
);
CREATE INDEX events_time ON events(published DESC);
CREATE INDEX events_item ON events(item_id, published DESC);
CREATE VIRTUAL TABLE search USING fts5(content,tokenize='trigram');
CREATE TABLE digests (
    id INTEGER PRIMARY KEY, start TEXT NOT NULL, end TEXT NOT NULL, version INTEGER NOT NULL,
    created TEXT NOT NULL, status TEXT NOT NULL, count INTEGER NOT NULL,
    failures TEXT NOT NULL, snapshot TEXT NOT NULL, markdown TEXT NOT NULL, UNIQUE(end,version)
);
CREATE TABLE included (
    digest_id INTEGER NOT NULL REFERENCES digests, event_id INTEGER NOT NULL REFERENCES events,
    PRIMARY KEY(digest_id,event_id)
);
CREATE INDEX included_event ON included(event_id);
CREATE TABLE deliveries (
    period TEXT NOT NULL, channel TEXT NOT NULL, state TEXT NOT NULL,
    updated TEXT NOT NULL, message TEXT NOT NULL, PRIMARY KEY(period,channel)
);
CREATE TABLE misses (
    id INTEGER PRIMARY KEY, created TEXT NOT NULL, url TEXT NOT NULL, note TEXT NOT NULL
);
CREATE TABLE ratings (
    id INTEGER PRIMARY KEY, item_id INTEGER REFERENCES items, created TEXT NOT NULL, rating TEXT NOT NULL
);
CREATE TABLE sync_runs (
    id INTEGER PRIMARY KEY, created TEXT NOT NULL, success INTEGER NOT NULL,
    failures TEXT NOT NULL, count INTEGER NOT NULL
);
