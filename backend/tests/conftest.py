from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from memorymesh.engine import Engine
from memorymesh.policy import load_packs
from memorymesh.query import Memory
from memorymesh.store import DEFAULT_DSN, Store, connect

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios"
TEST_DB = "memorymesh_test"


@pytest.fixture(scope="session")
def dsn() -> str:
    base = os.environ.get("MEMORYMESH_DSN", DEFAULT_DSN)
    try:
        admin = psycopg.connect(base, autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL is not reachable at {base}: run `docker compose up -d` in the repo root ({exc})")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    test_dsn = make_conninfo(base, dbname=TEST_DB)
    with connect(test_dsn) as conn:
        Store(conn).init_schema()
    return test_dsn


@pytest.fixture(scope="session")
def packs():
    return load_packs(SCENARIOS / "packs")


@pytest.fixture
def mesh(dsn, packs):
    conn = connect(dsn)
    store = Store(conn)
    yield Engine(store, packs), Memory(store, packs)
    conn.close()


@pytest.fixture
def tenant() -> str:
    return f"t-{uuid.uuid4().hex[:8]}"
