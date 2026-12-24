CREATE TABLE complaint_photos (
    complaint_id uuid NOT NULL REFERENCES complaints(id),
    slot smallint NOT NULL CHECK (slot BETWEEN 1 AND 4),
    filename text NOT NULL,
    content bytea NOT NULL,
    preview bytea,
    PRIMARY KEY (complaint_id, slot)
);

-- Preserve legacy attachment bytes and their original download address.
INSERT INTO complaint_photos (complaint_id, slot, filename, content)
SELECT id, 1, coalesce(filename, 'attachment'), attachment
FROM complaints WHERE attachment IS NOT NULL;

ALTER TABLE complaints DROP COLUMN filename, DROP COLUMN attachment;
