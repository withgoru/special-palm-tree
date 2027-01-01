-- A key that can only save links, for the iPhone Shortcut (issue #96). At most one per
-- user; only its hash is kept.
CREATE TABLE save_keys (
    user_id INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    key_hash TEXT NOT NULL UNIQUE,
    created_at INTEGER NOT NULL,
    last_used_at INTEGER
);
