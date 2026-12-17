from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout


class Database:
    def __init__(self, url: str, max_size: int = 10):
        self.url = url
        self.pool = ConnectionPool(url, min_size=1, max_size=max_size, open=False,
                                   kwargs={"row_factory": dict_row}, name="schoolsync")

    def open(self, timeout: float = 10) -> None:
        try:
            self.pool.open(wait=True, timeout=timeout)
        except PoolTimeout:
            self.pool.close()
            raise RuntimeError(f"Can't connect to PostgreSQL ({self.describe()}) within {timeout:g}s. "
                               "Is it running, and is DATABASE_URL right?") from None

    def describe(self) -> str:
        """Where we connect, for messages: host, port and database, never the password."""
        try:
            info = conninfo_to_dict(self.url)
        except Exception:
            return "DATABASE_URL could not be parsed"
        return f"host={info.get('host', 'localhost')} port={info.get('port', '5432')} dbname={info.get('dbname', '?')}"

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """One transaction: committed when the block ends, rolled back if it raises."""
        with self.pool.connection() as conn:
            yield conn
