ALTER TABLE documents
    ADD COLUMN account text NOT NULL DEFAULT 'sample',
    ADD COLUMN source_key text,
    ADD COLUMN part text NOT NULL DEFAULT '',
    ADD COLUMN digest text,
    ADD COLUMN encoder text,
    ADD COLUMN metadata jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN sent_at timestamptz,
    ADD COLUMN status text NOT NULL DEFAULT 'indexed',
    ADD COLUMN original text,
    ADD UNIQUE(owner, account, source_key, part);

ALTER TABLE chunks DROP CONSTRAINT chunks_pkey,
    ADD COLUMN ordinal int NOT NULL DEFAULT 0,
    ADD COLUMN location text NOT NULL DEFAULT '',
    ADD COLUMN terms tsvector GENERATED ALWAYS AS (to_tsvector('simple',content)) STORED,
    ADD PRIMARY KEY(owner,document,ordinal);

CREATE INDEX chunks_terms ON chunks USING gin(terms);
CREATE INDEX mail_date ON documents(owner,sent_at DESC);
GRANT UPDATE, DELETE ON documents, chunks TO rag_runtime;
