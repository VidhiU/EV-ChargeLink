CREATE INDEX ix_listing_appeals_pending ON listing_appeals (created_at DESC, id DESC)
    WHERE status = 'requested';
