import pytest
from app.services.queue_service import QueueService
from app.models import JobState, JobPriority, Job
from app.database import get_db

def test_enqueue_success():
    cmd = "echo 'hello'"
    job = QueueService.enqueue(command=cmd, priority="high", delay_seconds=10, max_retries=5, timeout=120)
    
    assert job.id is not None
    assert job.command == cmd
    assert job.state == JobState.PENDING.value
    assert job.priority == JobPriority.HIGH.value
    assert job.attempts == 0
    assert job.max_retries == 5
    assert job.timeout == 120
    assert job.next_retry_time is not None

    # Query from db to verify persistence
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        assert db_job is not None
        assert db_job.command == cmd

def test_enqueue_defaults():
    cmd = "echo 'default'"
    job = QueueService.enqueue(command=cmd)
    
    assert job.priority == JobPriority.MEDIUM.value
    assert job.max_retries == 3  # default
    assert job.timeout == 3600
    assert job.attempts == 0

def test_enqueue_invalid_command():
    with pytest.raises(ValueError, match="Command cannot be empty"):
        QueueService.enqueue(command="   ")

def test_enqueue_invalid_retries():
    with pytest.raises(ValueError, match="Max retries cannot be negative"):
        QueueService.enqueue(command="echo", max_retries=-1)

def test_enqueue_invalid_timeout():
    with pytest.raises(ValueError, match="Timeout must be a positive integer"):
        QueueService.enqueue(command="echo", timeout=0)
