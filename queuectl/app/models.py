import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Integer, DateTime, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class JobState(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD = "dead"

class JobPriority(int, enum.Enum):
    LOW = 0
    MEDIUM = 1
    HIGH = 2

    @classmethod
    def from_str(cls, value: str) -> "JobPriority":
        val_lower = value.lower()
        if val_lower == "low":
            return cls.LOW
        elif val_lower == "high":
            return cls.HIGH
        return cls.MEDIUM

    def to_str(self) -> str:
        if self == JobPriority.LOW:
            return "low"
        elif self == JobPriority.HIGH:
            return "high"
        return "medium"

class Job(Base):
    __tablename__ = "jobs"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    command: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(
        String(20), 
        default=JobState.PENDING.value, 
        nullable=False,
        index=True
    )
    priority: Mapped[int] = mapped_column(Integer, default=JobPriority.MEDIUM.value, nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, 
        default=lambda: datetime.now(timezone.utc), 
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, 
        default=lambda: datetime.now(timezone.utc), 
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    next_retry_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    worker_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    exit_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timeout: Mapped[int] = mapped_column(Integer, default=3600, nullable=False)  # Execution timeout in seconds
    duration: Mapped[Optional[float]] = mapped_column(Integer, nullable=True)     # execution duration in seconds

class ConfigItem(Base):
    __tablename__ = "config"
    
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
