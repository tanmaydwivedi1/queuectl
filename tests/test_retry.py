from datetime import datetime, timezone, timedelta
import pytest
from app.retry.backoff import calculate_backoff_delay, get_next_retry_time
from app.workers.worker import Worker
from app.services.queue_service import QueueService
from app.models import Job, JobState
from app.database import get_db

def test_backoff_delay_calculation():
    # retry_base = 2.0 (default)
    # 2.0 ** 1 = 2
    # 2.0 ** 2 = 4
    # 2.0 ** 3 = 8
    assert calculate_backoff_delay(1) == 2.0
    assert calculate_backoff_delay(2) == 4.0
    assert calculate_backoff_delay(3) == 8.0

@pytest.mark.asyncio
async def test_job_not_claimed_before_retry_time():
    # Create job that failed and has a future next_retry_time
    job = QueueService.enqueue("echo test")
    
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        db_job.state = JobState.PENDING.value
        db_job.next_retry_time = datetime.now(timezone.utc) + timedelta(seconds=10)
        db.commit()

    worker = Worker(worker_id="test_retry_worker")
    
    # Claim job - should return None because next_retry_time is in the future
    claimed = worker._claim_job()
    assert claimed is None

@pytest.mark.asyncio
async def test_job_claimed_after_retry_time():
    # Create job with past next_retry_time
    job = QueueService.enqueue("echo test")
    
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        db_job.state = JobState.PENDING.value
        db_job.next_retry_time = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    worker = Worker(worker_id="test_retry_worker")
    
    # Claim job - should succeed because next_retry_time is in the past
    claimed = worker._claim_job()
    assert claimed is not None
    assert claimed.id == job.id
