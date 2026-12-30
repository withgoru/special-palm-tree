-- The item list reads each subscribed feed newest first (docs/design.md section 5).
CREATE INDEX items_feed_time
    ON items (feed_id, coalesce(published_at, created_at) DESC, id DESC);
