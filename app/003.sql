CREATE TABLE gmail_links (
    owner uuid REFERENCES users NOT NULL,
    address text NOT NULL,
    protected bytea NOT NULL,
    selection jsonb NOT NULL,
    checkpoint text,
    pending text[] NOT NULL DEFAULT '{}',
    encoder text,
    synced_at timestamptz,
    PRIMARY KEY (owner, address)
);
ALTER TABLE gmail_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE gmail_links FORCE ROW LEVEL SECURITY;
CREATE POLICY own_links ON gmail_links TO rag_runtime
    USING (owner = tenant()) WITH CHECK (owner = tenant());
GRANT SELECT, INSERT, UPDATE, DELETE ON gmail_links TO rag_runtime;
