"""Active versions (the bonus): one stable read view per dataset, and activation history.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    -- The version readers see when they don't ask for one. `view_name` is clean.a_<hash of tenant
    -- and dataset>: stable, never built from client text, and never truncated into another name.
    CREATE TABLE active_versions (
        tenant_id     TEXT        NOT NULL,
        dataset       TEXT        NOT NULL,
        version       INTEGER     NOT NULL,
        job_id        TEXT        NOT NULL REFERENCES build_jobs (id),
        view_name     TEXT        NOT NULL UNIQUE,
        activated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id, dataset),
        FOREIGN KEY (tenant_id, dataset, version) REFERENCES dataset_versions (tenant_id, dataset, version)
    );

    -- Every activation and rollback. Activations not yet rolled back (undone_at IS NULL) form a
    -- stack: the newest is the active version, the one below it is where a rollback goes.
    CREATE TABLE activation_history (
        id                BIGSERIAL PRIMARY KEY,
        tenant_id         TEXT        NOT NULL,
        dataset           TEXT        NOT NULL,
        action            TEXT        NOT NULL CHECK (action IN ('activate', 'rollback')),
        version           INTEGER     NOT NULL,
        previous_version  INTEGER,
        job_id            TEXT        NOT NULL REFERENCES build_jobs (id),
        undone_at         TIMESTAMPTZ,
        created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    );
    CREATE INDEX activation_history_dataset_idx ON activation_history (tenant_id, dataset, id);
    """)


def downgrade() -> None:
    op.execute("""
    DO $$
    DECLARE name TEXT;
    BEGIN
        FOR name IN SELECT view_name FROM active_versions LOOP
            EXECUTE format('DROP VIEW IF EXISTS clean.%I', name);
        END LOOP;
    END $$;
    DROP TABLE activation_history;
    DROP TABLE active_versions;
    """)
