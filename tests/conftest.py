import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.main import create_app

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "db" / "001_initial.sql"


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail(
            "Set TEST_DATABASE_URL to a PostgreSQL database (see README).",
            pytrace=False,
        )
    return url


@pytest.fixture
def test_database(database_url):
    schema = f"test_{uuid4().hex}"
    schema_identifier = sql.Identifier(schema)
    options = conninfo_to_dict(database_url).get("options", "")
    scoped_url = make_conninfo(
        database_url, options=f"{options} -csearch_path={schema}"
    )

    # Each test gets a disposable schema; leave the application's tables alone.
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema_identifier))
        try:
            with psycopg.connect(scoped_url, autocommit=True) as conn:
                conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
            yield scoped_url
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema_identifier))


@pytest.fixture
def db(test_database):
    with psycopg.connect(test_database, autocommit=True) as conn:
        yield conn


@pytest.fixture
def client(test_database):
    with TestClient(create_app(test_database)) as test_client:
        yield test_client
