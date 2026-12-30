-- The list reads a user's saved items newest first (docs/design.md section 5).
CREATE INDEX items_saved_time
    ON items (owner_id, coalesce(published_at, created_at) DESC, id DESC)
    WHERE owner_id IS NOT NULL;
