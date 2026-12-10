"""
Shared pytest fixtures for PCOS backend tests.
"""
import pytest


@pytest.fixture(autouse=True)
def isolated_test_database(tmp_path, monkeypatch):
    """Keep every test away from the real development database.

    Patching ``DB_PATH`` instead of ``get_connection`` is important: several
    store modules import the connection factory at module import time.  The
    factory still reads ``memory_store.DB_PATH`` when called, so this single
    patch also covers those existing aliases without leaking replacement
    functions between tests.
    """
    import app.db.memory_store as memory_store

    database = tmp_path / "pcos-test.db"
    monkeypatch.setattr(memory_store, "DB_PATH", str(database))
    return database


@pytest.fixture
def tmp_db(isolated_test_database):
    """Provide a clean temporary SQLite DB with all tables initialised."""
    from app.db.pipeline_store import init_pipeline_tables
    from app.db.automation_store import init_automation_tables

    init_pipeline_tables()
    init_automation_tables()
    return isolated_test_database
