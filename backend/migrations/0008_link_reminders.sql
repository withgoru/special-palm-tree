-- A short note on a link, and a reminder on a date (issue #95). The code that runs
-- before this one names none of these, and every new column has a default.
ALTER TABLE items ADD COLUMN memo TEXT NOT NULL DEFAULT '';
-- When the reminders of a user go out: an IANA zone (NULL until one is set, which a
-- reminder needs) and minutes after midnight there, 08:30 unless changed.
ALTER TABLE users ADD COLUMN time_zone TEXT;
ALTER TABLE users ADD COLUMN remind_minute INTEGER NOT NULL DEFAULT 510
    CHECK (remind_minute BETWEEN 0 AND 1439);

-- The second send of a link, apart from that of saving it: deliveries is keyed by
-- user and item alone, which the earlier code relies on. The user is the item's
-- owner. Nothing is queued ahead: the job sends on the date, or never.
CREATE TABLE reminders (
    item_id INTEGER PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    on_date TEXT NOT NULL CHECK (on_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    -- read: the link was read by then, so nothing was sent.
    status TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting', 'sent', 'missed', 'read')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at INTEGER NOT NULL DEFAULT 0
);
-- The job looks for what is due every minute.
CREATE INDEX reminders_waiting ON reminders (on_date) WHERE status = 'waiting';
