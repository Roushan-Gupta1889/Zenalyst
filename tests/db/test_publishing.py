"""Publishing builds of the same version at the same moment."""
import threading
import time

import psycopg
from conftest import GV, col
from psycopg.rows import dict_row

from app.db import builds


def test_concurrent_publishes_supersede_instead_of_leaking(gv, make_dataset, database_url):
    ds = make_dataset(GV, [{"Code": "A"}])
    version = gv.suggest(ds, [col("Code", "student_id", pid=True)])["version"]

    def connect():
        return psycopg.connect(database_url, row_factory=dict_row)

    with connect() as first, connect() as second:
        job1, job2 = builds.create(first, GV, ds, version), builds.create(second, GV, ds, version)
        first.commit(), second.commit()

        builds.publish(first, job1, 1, 1, 0)  # not committed yet: holds the per-version lock

        def publish_second():
            builds.publish(second, job2, 1, 1, 0)
            second.commit()

        racer = threading.Thread(target=publish_second)
        racer.start()
        time.sleep(0.5)
        assert racer.is_alive()  # waiting for the first publish
        first.commit()
        racer.join(timeout=10)

    with connect() as conn:
        superseded = conn.execute("SELECT superseded_at FROM build_jobs WHERE id = %s", (job1.id,)).fetchone()
        assert builds.published_job(conn, GV, ds, version) == job2.id
    assert superseded["superseded_at"] is not None  # job1's table will be cleaned up, not leaked
