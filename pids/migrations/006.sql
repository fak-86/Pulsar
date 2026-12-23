-- Discord messages that carry one digest item each, so a reaction can save that item.
CREATE TABLE IF NOT EXISTS discord_posts (
    message_id TEXT PRIMARY KEY, channel TEXT NOT NULL,
    item_id INTEGER NOT NULL REFERENCES items ON DELETE CASCADE,
    created TEXT NOT NULL, reacted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS discord_posts_item ON discord_posts(item_id)
