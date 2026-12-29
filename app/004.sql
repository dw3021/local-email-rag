CREATE TABLE drive_links (
    owner uuid NOT NULL REFERENCES users,
    address text NOT NULL,
    protected bytea NOT NULL,
    file_ids text[] NOT NULL,
    PRIMARY KEY (owner, address)
);
ALTER TABLE drive_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE drive_links FORCE ROW LEVEL SECURITY;
CREATE POLICY own_drive_links ON drive_links TO rag_runtime
    USING (owner = tenant()) WITH CHECK (owner = tenant());
GRANT SELECT, INSERT, UPDATE, DELETE ON drive_links TO rag_runtime;
