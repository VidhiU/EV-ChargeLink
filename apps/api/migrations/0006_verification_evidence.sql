ALTER TABLE submission_proofs DROP CONSTRAINT submission_proofs_station_revision_id_key;
ALTER TABLE submission_proofs DROP CONSTRAINT submission_proofs_charger_revision_id_key;
ALTER TABLE submission_proofs ADD COLUMN document_type text NOT NULL DEFAULT 'legacy_sample';
ALTER TABLE submission_proofs ADD CONSTRAINT submission_proof_document_type CHECK (
    document_type = 'legacy_sample'
    OR (station_revision_id IS NOT NULL AND document_type IN ('setup_photo', 'installation_photo'))
    OR (charger_revision_id IS NOT NULL AND document_type IN ('charger_datasheet', 'charger_photo'))
);
ALTER TABLE submission_proofs ADD UNIQUE (station_revision_id, document_type);
ALTER TABLE submission_proofs ADD UNIQUE (charger_revision_id, document_type);
CREATE INDEX ix_submission_proof_content_hash ON submission_proofs (sha256(content));

CREATE TABLE operator_documents (
    id uuid PRIMARY KEY,
    operator_id uuid NOT NULL REFERENCES operator_profiles(account_id),
    document_type text NOT NULL CHECK (document_type IN ('business_registration', 'signatory_id', 'identity_proof', 'property_permission', 'utility_bill')),
    filename varchar(120) NOT NULL,
    content bytea NOT NULL,
    is_current boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX uq_current_operator_document ON operator_documents (operator_id, document_type) WHERE is_current;
CREATE INDEX ix_operator_document_content_hash ON operator_documents (sha256(content));

ALTER TABLE verification_settings ADD COLUMN required_authorized_documents text[] NOT NULL DEFAULT ARRAY['business_registration', 'signatory_id']
    CHECK (required_authorized_documents <@ ARRAY['business_registration', 'signatory_id']);
ALTER TABLE verification_settings ADD COLUMN required_private_documents text[] NOT NULL DEFAULT ARRAY['identity_proof', 'property_permission', 'utility_bill']
    CHECK (required_private_documents <@ ARRAY['identity_proof', 'property_permission', 'utility_bill']);

ALTER TABLE listing_verifications ADD COLUMN rules_snapshot jsonb;
ALTER TABLE listing_verifications ADD COLUMN checks jsonb NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE verification_operator_documents (
    verification_id uuid NOT NULL REFERENCES listing_verifications(id),
    document_id uuid NOT NULL REFERENCES operator_documents(id),
    PRIMARY KEY (verification_id, document_id)
);
CREATE INDEX ix_verification_operator_documents_document ON verification_operator_documents (document_id);
