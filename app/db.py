from fastapi import Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import DATABASE_URL


def create_pool() -> ConnectionPool:
    pool = ConnectionPool(
        DATABASE_URL,
        kwargs={"row_factory": dict_row},
        # Test each connection before handing it out, so a database restart
        # doesn't surface as a failed request.
        check=ConnectionPool.check_connection,
        open=True,
    )
    pool.wait(timeout=10)  # fail at startup if the database is unreachable
    return pool


def get_pool(request: Request) -> ConnectionPool:
    return request.app.state.pool
