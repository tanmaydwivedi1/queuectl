import os
from contextlib import contextmanager
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, Session
from app.models import Base

# Path to database file
DATABASE_URL = os.getenv("QUEUECTL_DATABASE_URL")
if not DATABASE_URL:
    WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    DB_FILE = os.path.join(WORKSPACE_DIR, "queuectl.db")
    DATABASE_URL = f"sqlite:///{DB_FILE}"


# Create SQLAlchemy engine
engine = create_engine(
    DATABASE_URL,
    connect_args={"timeout": 30.0, "check_same_thread": False}
)

# SQLite pragmas for concurrent reliability (WAL mode, busy_timeout)
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=30000;")  # 30 seconds busy timeout
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()

# Session factories
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

def init_db():
    """Initializes the database schema."""
    Base.metadata.create_all(bind=engine)

@contextmanager
def get_db():
    """Standard session context manager."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@contextmanager
def get_immediate_db():
    """
    Session context manager that begins an IMMEDIATE transaction.
    This is critical for SQLite to prevent deadlocks and ensure atomic claims.
    """
    db = SessionLocal()
    try:
        # Forcing SQLite to start an immediate write transaction
        db.execute(text("BEGIN IMMEDIATE"))
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
