-- Projects and their gate results. Applied once by `assembler migrate` (or on
-- service start) and recorded in schema_migrations; never edit an applied file,
-- add the next number instead.

CREATE TABLE projects (
    id            text        PRIMARY KEY,
    name          text        NOT NULL,
    root          text        NOT NULL,
    package       text        NOT NULL,
    current_stage text        NOT NULL,
    created       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE gate_results (
    id         bigserial   PRIMARY KEY,
    project_id text        NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    stage      text        NOT NULL,
    passed     boolean     NOT NULL,
    checks     jsonb       NOT NULL,
    time       timestamptz NOT NULL DEFAULT now()
);

-- The one query that matters: the latest result per stage for one project.
CREATE INDEX gate_results_latest ON gate_results (project_id, stage, time DESC);
