CREATE EXTENSION vector;
CREATE ROLE rag_runtime LOGIN NOSUPERUSER NOBYPASSRLS;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE TABLE users (
    id uuid PRIMARY KEY,
    username text UNIQUE NOT NULL,
    password_hash text NOT NULL
);
-- Only the login lookup can read hashes. No direct table access for the app.
CREATE FUNCTION lookup_login(requested text) RETURNS TABLE(id uuid, password_hash text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT u.id, u.password_hash FROM public.users u WHERE u.username = requested
$$;
REVOKE ALL ON FUNCTION lookup_login(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION lookup_login(text) TO rag_runtime;

CREATE TABLE documents (
    owner uuid REFERENCES users NOT NULL,
    id uuid NOT NULL,
    parent uuid,
    title text NOT NULL,
    body text NOT NULL,
    PRIMARY KEY (owner, id),
    FOREIGN KEY (owner, parent) REFERENCES documents(owner, id)
);
CREATE TABLE chunks (
    owner uuid NOT NULL,
    document uuid NOT NULL,
    page int NOT NULL CHECK (page > 0),
    content text NOT NULL,
    embedding vector(768) NOT NULL,
    PRIMARY KEY (owner, document, page),
    FOREIGN KEY (owner, document) REFERENCES documents(owner, id)
);

CREATE FUNCTION tenant() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.user_id', true), '')::uuid
$$;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;
CREATE POLICY own_docs ON documents TO rag_runtime
    USING (owner = tenant()) WITH CHECK (owner = tenant());
CREATE POLICY own_chunks ON chunks TO rag_runtime
    USING (owner = tenant()) WITH CHECK (owner = tenant());
GRANT SELECT, INSERT ON documents, chunks TO rag_runtime;
