-- A link is an address the user added by hand; it is listed apart from feed posts.
ALTER TABLE items ADD COLUMN is_link INTEGER NOT NULL DEFAULT 0 CHECK (is_link IN (0, 1));
-- What was saved by its address before. A copy of a post has a source or, if that is
-- gone, mostly a summary; a direct save never had one.
UPDATE items SET is_link = 1
    WHERE owner_id IS NOT NULL AND source_item_id IS NULL AND summary = '';
-- The link list reads a user's links newest first.
CREATE INDEX items_link_time
    ON items (owner_id, coalesce(published_at, created_at) DESC, id DESC)
    WHERE is_link = 1;
