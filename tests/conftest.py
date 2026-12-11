import os
from pathlib import Path

# Point the app at the test database BEFORE anything imports app.config.
# load_dotenv() doesn't override existing variables, so this wins over .env.
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL", "postgresql://bolna:bolna@localhost:5432/bolna_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg import sql  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def _create_test_database() -> None:
    """Create the test database if it doesn't exist yet."""
    dbname = conninfo_to_dict(TEST_DATABASE_URL)["dbname"]
    # Connect to the built-in "postgres" database to create ours.
    admin_url = make_conninfo(TEST_DATABASE_URL, dbname="postgres")
    # CREATE DATABASE can't run inside a transaction, hence autocommit.
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
        ).fetchone()
        if not exists:
            conn.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname))
            )


def _run_migrations() -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def db_url() -> str:
    _create_test_database()
    _run_migrations()
    return TEST_DATABASE_URL


@pytest.fixture(autouse=True)
def clean_tables(db_url):
    """Every test starts with empty tables."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("TRUNCATE call_events, calls")


@pytest.fixture(scope="session")
def client(db_url):
    from app.main import app

    # Using TestClient as a context manager runs the app's lifespan,
    # so the connection pool is opened and closed properly.
    with TestClient(app) as test_client:
        yield test_client
