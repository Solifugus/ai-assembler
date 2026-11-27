-- The retrieval corpus: documents, their chunks, full-text and vector indexes.
-- Children (parent_id set) are what search matches; parents are what the model reads.
-- The embedding dimension is that of nomic-embed-text; another model is a new migration.

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE TABLE documents (
    id       text PRIMARY KEY,
    path     text NOT NULL UNIQUE,
    title    text NOT NULL,
    digest   text NOT NULL,
    ingested timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    id          text PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    parent_id   text REFERENCES chunks (id) ON DELETE CASCADE,
    heading     text NOT NULL,
    position    integer NOT NULL,
    text        text NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || text)) STORED,
    embedding   public.vector(768)
);

CREATE INDEX chunks_document ON chunks (document_id);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding ON chunks USING hnsw (embedding public.vector_cosine_ops);
