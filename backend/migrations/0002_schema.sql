-- Data model of docs/design.md section 3. Times are unix seconds (UTC).
-- D1 always enforces foreign keys, so the ON DELETE actions below run in production.

CREATE TABLE users (
    -- AUTOINCREMENT: an id kept in deleted_accounts must not be given to a new account.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE CHECK (email = lower(trim(email))),
    webhook_enc TEXT,
    webhook_status TEXT NOT NULL DEFAULT 'none' CHECK (webhook_status IN ('none', 'ok', 'invalid')),
    webhook_blocked_until INTEGER,
    locale TEXT NOT NULL DEFAULT 'en' CHECK (locale IN ('ko', 'en')),
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE TABLE invites (
    email TEXT NOT NULL UNIQUE CHECK (email = lower(trim(email))),
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE TABLE rate_events (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX rate_events_user_kind ON rate_events (user_id, kind, created_at);

CREATE TABLE app_state (
    key TEXT NOT NULL PRIMARY KEY,
    value TEXT NOT NULL
);

-- No foreign key: the row outlives the account.
CREATE TABLE deleted_accounts (
    user_id INTEGER PRIMARY KEY,
    deleted_at INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE TABLE login_codes (
    id INTEGER PRIMARY KEY,
    email_hash TEXT NOT NULL,
    challenge_hash TEXT NOT NULL,
    -- Nullable: a request that sends no mail still counts toward the IP limit.
    code_hash TEXT,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    used_at INTEGER,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    ip_hash TEXT NOT NULL
);
CREATE INDEX login_codes_challenge ON login_codes (challenge_hash);
CREATE INDEX login_codes_email ON login_codes (email_hash, created_at);
CREATE INDEX login_codes_ip ON login_codes (ip_hash, created_at);
CREATE INDEX login_codes_created ON login_codes (created_at);

CREATE TABLE sessions (
    token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX sessions_user ON sessions (user_id);

CREATE TABLE feeds (
    -- AUTOINCREMENT: work in flight must never attach to a reused id.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'ok', 'error', 'stopped')),
    etag TEXT,
    last_modified TEXT,
    initialized_at INTEGER,
    next_fetch_at INTEGER NOT NULL DEFAULT (unixepoch()),
    fail_count INTEGER NOT NULL DEFAULT 0 CHECK (fail_count >= 0),
    last_error TEXT,
    last_success_at INTEGER,
    resumed_at INTEGER
);

-- A subscribed feed cannot be deleted (no ON DELETE action on feed_id).
CREATE TABLE subscriptions (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    feed_id INTEGER NOT NULL REFERENCES feeds (id),
    first_sent_at INTEGER,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    notify INTEGER NOT NULL DEFAULT 1 CHECK (notify IN (0, 1)),
    PRIMARY KEY (user_id, feed_id)
) WITHOUT ROWID;
CREATE INDEX subscriptions_feed ON subscriptions (feed_id);

-- A row is either a feed item (feed_id) or a saved URL (owner_id), never both.
CREATE TABLE items (
    -- AUTOINCREMENT: work in flight must never attach to a reused id.
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id INTEGER REFERENCES feeds (id) ON DELETE CASCADE,
    owner_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
    dedupe_key TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    published_at INTEGER,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    source_item_id INTEGER REFERENCES items (id) ON DELETE SET NULL,
    CHECK ((feed_id IS NULL) <> (owner_id IS NULL)),
    CHECK (source_item_id IS NULL OR owner_id IS NOT NULL),
    UNIQUE (feed_id, dedupe_key)
);
-- Counting a feed's recent items.
CREATE INDEX items_feed_created ON items (feed_id, created_at);
CREATE UNIQUE INDEX items_saved_dedupe ON items (owner_id, dedupe_key) WHERE feed_id IS NULL;
-- For the foreign key actions: the partial unique index above cannot serve them.
CREATE INDEX items_owner ON items (owner_id) WHERE owner_id IS NOT NULL;
CREATE INDEX items_source ON items (source_item_id) WHERE source_item_id IS NOT NULL;

CREATE TABLE item_states (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    read_at INTEGER,
    PRIMARY KEY (user_id, item_id)
) WITHOUT ROWID;
CREATE INDEX item_states_item ON item_states (item_id);

CREATE TABLE deliveries (
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at INTEGER NOT NULL DEFAULT (unixepoch()),
    sent_at INTEGER,
    PRIMARY KEY (user_id, item_id)
) WITHOUT ROWID;
CREATE INDEX deliveries_item ON deliveries (item_id);
CREATE INDEX deliveries_pending ON deliveries (next_attempt_at) WHERE status = 'pending';
