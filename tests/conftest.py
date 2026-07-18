import os
import sys

# Set test database path before importing any app modules
TEST_DB_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_queuectl.db")
os.environ["QUEUECTL_DATABASE_URL"] = f"sqlite:///{TEST_DB_FILE}"

# Add queuectl directory to Python path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "queuectl"))

import pytest
from sqlalchemy import create_engine
from app.database import engine, init_db
from app.models import Base
from app.config.config_service import ConfigService

@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Initializes the database schema once for the test session."""
    init_db()
    ConfigService.seed_defaults()
    yield
    # Clean up test DB file after session completes
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except OSError:
            pass
            
    # Clean up WAL and shm files
    for ext in ["-wal", "-shm"]:
        path = TEST_DB_FILE + ext
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
    # Clean up test workers pid file
    pid_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".workers.pid")
    if os.path.exists(pid_file):
        try:
            os.remove(pid_file)
        except OSError:
            pass

@pytest.fixture(autouse=True)
def clean_database():
    """Cleans all tables before each test to ensure test isolation."""
    # Truncate all records
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    # Re-seed defaults
    ConfigService.seed_defaults()
    yield
