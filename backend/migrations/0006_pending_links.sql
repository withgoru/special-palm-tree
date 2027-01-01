-- A saved address is stored at once; the periodic job reads its page afterwards
-- (issue #94). NULL: nothing to read. Else whether it is then sent to Discord.
ALTER TABLE items ADD COLUMN pending_notify INTEGER CHECK (pending_notify IN (0, 1));
-- Set before the page is read, so that a run that dies does not read it again.
ALTER TABLE items ADD COLUMN pending_tries INTEGER NOT NULL DEFAULT 0;
-- The job looks for pending links every minute.
CREATE INDEX items_pending ON items (owner_id, id) WHERE pending_notify IS NOT NULL;
