# Migrations

Stage 1, task "Put the schema under migration" (lesson 1, §4). The schema lives here as
numbered SQL files, `001_<what>.sql`, `002_<what>.sql`, applied in order by
`src/<project>/db.py` in one transaction each and recorded in a `schema_migrations`
table so a file is applied once. Never edit an applied file; add the next number.

The first migration creates the table for the resource the service exposes, with one
index you can justify in a comment above it (which query, measured how). Postgres DDL
is transactional, so a failed migration leaves nothing half-applied.

Alternatives, and why not here: Alembic with SQLAlchemy models is the common choice
when an ORM is already in use; for a handful of tables and the full-text and vector
SQL that stage 3 adds, plain SQL reads better and teaches the database rather than a
query builder.
