"""Initial schema: suggestions, versions, build jobs, published builds and rejected values.

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    -- The service reads raw rows; seed/load_seed.py creates and fills this table with the same
    -- definition (IF NOT EXISTS), so migrating before or after seeding both work.
    CREATE TABLE IF NOT EXISTS raw_records (
        id           BIGSERIAL PRIMARY KEY,
        tenant_id    TEXT        NOT NULL,
        dataset      TEXT        NOT NULL,
        source_file  TEXT        NOT NULL,
        source_row   INTEGER     NOT NULL,
        row_data     JSONB       NOT NULL,
        received_at  TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS raw_records_tenant_dataset_idx
        ON raw_records (tenant_id, dataset, source_file, source_row);

    -- Clean tables live in their own schema, one table per build, named from the build's ID
    -- (never from client data): clean.b_<job id>.
    CREATE SCHEMA IF NOT EXISTS clean;

    CREATE TABLE suggestions (
        id           TEXT PRIMARY KEY,
        tenant_id    TEXT        NOT NULL,
        dataset      TEXT        NOT NULL,
        columns      JSONB       NOT NULL,
        decision     TEXT        NOT NULL CHECK (decision IN ('approved', 'needs_review', 'rejected')),
        version      INTEGER,
        change_type  TEXT,
        checks       JSONB       NOT NULL,
        approved_by  TEXT,
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX suggestions_tenant_dataset_idx ON suggestions (tenant_id, dataset);

    CREATE TABLE dataset_versions (
        tenant_id      TEXT        NOT NULL,
        dataset        TEXT        NOT NULL,
        version        INTEGER     NOT NULL CHECK (version >= 1),
        columns        JSONB       NOT NULL,
        change_type    TEXT        NOT NULL,
        suggestion_id  TEXT        NOT NULL REFERENCES suggestions (id),
        created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, dataset, version)
    );

    -- Versions can never be changed (rule 7), even by a bug in the service.
    CREATE FUNCTION forbid_version_changes() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'dataset versions are immutable: version % of %/% cannot be changed',
            OLD.version, OLD.tenant_id, OLD.dataset;
    END $$;
    CREATE TRIGGER dataset_versions_immutable
        BEFORE UPDATE OR DELETE ON dataset_versions
        FOR EACH ROW EXECUTE FUNCTION forbid_version_changes();

    CREATE TABLE build_jobs (
        id                TEXT PRIMARY KEY,
        tenant_id         TEXT        NOT NULL,
        dataset           TEXT        NOT NULL,
        version           INTEGER     NOT NULL,
        status            TEXT        NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
        rows_received     BIGINT,
        rows_loaded       BIGINT,
        rows_rejected     BIGINT,
        error             TEXT,
        created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
        started_at        TIMESTAMPTZ,
        finished_at       TIMESTAMPTZ,
        superseded_at     TIMESTAMPTZ,  -- a newer build of the same version was published
        table_dropped_at  TIMESTAMPTZ,  -- its clean table was cleaned up after the grace period
        FOREIGN KEY (tenant_id, dataset, version) REFERENCES dataset_versions (tenant_id, dataset, version)
    );
    CREATE INDEX build_jobs_superseded_idx ON build_jobs (superseded_at) WHERE table_dropped_at IS NULL;

    -- Which build readers see for each version. Pointing a version at a new build is one
    -- UPDATE inside the build's transaction, so a half-built table is never visible.
    CREATE TABLE published_builds (
        tenant_id     TEXT        NOT NULL,
        dataset       TEXT        NOT NULL,
        version       INTEGER     NOT NULL,
        job_id        TEXT        NOT NULL REFERENCES build_jobs (id),
        published_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, dataset, version),
        FOREIGN KEY (tenant_id, dataset, version) REFERENCES dataset_versions (tenant_id, dataset, version)
    );

    -- Every value a build couldn't load. `seq` is the page order: source_file, source_row, column.
    CREATE TABLE rejected_values (
        job_id       TEXT    NOT NULL REFERENCES build_jobs (id),
        seq          BIGINT  NOT NULL,
        source_file  TEXT    NOT NULL,
        source_row   INTEGER NOT NULL,
        column_name  TEXT,
        value        TEXT,
        reason       TEXT    NOT NULL CHECK (reason IN ('cannot_convert', 'empty_not_allowed', 'duplicate_id')),
        PRIMARY KEY (job_id, seq)
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE rejected_values;
    DROP TABLE published_builds;
    DROP TABLE build_jobs;
    DROP TRIGGER dataset_versions_immutable ON dataset_versions;
    DROP FUNCTION forbid_version_changes();
    DROP TABLE dataset_versions;
    DROP TABLE suggestions;
    DROP SCHEMA clean CASCADE;
    """)
