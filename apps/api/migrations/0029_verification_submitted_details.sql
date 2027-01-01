ALTER TABLE listing_verifications
    ADD COLUMN submitted_business_name varchar(120),
    ADD COLUMN submitted_contact_name varchar(120),
    ADD COLUMN submitted_station_address text;
