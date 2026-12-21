CREATE TABLE station_gallery_photos (
    id UUID PRIMARY KEY,
    station_revision_id UUID NOT NULL REFERENCES station_revisions(id),
    slot SMALLINT NOT NULL CHECK (slot BETWEEN 1 AND 4),
    filename VARCHAR(120) NOT NULL,
    content BYTEA NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 2097152),
    UNIQUE (station_revision_id, slot)
);
