import asyncio
import pytest
from app.workers.worker import Worker
from app.services.queue_service import QueueService
from app.models import JobState, Job
from app.database import get_db

@pytest.mark.asyncio
async def test_worker_claim_and_execute_success():
    # Enqueue standard successful command
    job = QueueService.enqueue("echo hello_world")
    
    worker = Worker(worker_id="test_worker_success")
    
    # Claim job
    claimed = worker._claim_job()
    assert claimed is not None
    assert claimed.id == job.id
    assert claimed.state == JobState.RUNNING.value
    assert claimed.worker_id == "test_worker_success"
    assert claimed.attempts == 1

    # Execute job
    await worker._execute_job(claimed)
    
    # Check DB update
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        assert db_job.state == JobState.COMPLETED.value
        assert db_job.exit_code == 0
        assert "hello_world" in db_job.output
        assert db_job.duration > 0

@pytest.mark.asyncio
async def test_worker_execute_failure():
    # Enqueue failing command (exit 1)
    job = QueueService.enqueue("exit 1", max_retries=2)
    worker = Worker(worker_id="test_worker_fail")
    
    # Claim and run
    claimed = worker._claim_job()
    assert claimed is not None
    await worker._execute_job(claimed)
    
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        # Should be in FAILED state because max_retries is 2 and attempts = 1
        assert db_job.state == JobState.FAILED.value
        assert db_job.exit_code == 1
        assert db_job.next_retry_time is not None
        assert db_job.last_error is not None

@pytest.mark.asyncio
async def test_worker_execute_timeout():
    # Enqueue a slow job with small timeout
    job = QueueService.enqueue("python -c \"import time; time.sleep(5)\"", timeout=1)
    worker = Worker(worker_id="test_worker_timeout")
    
    # Claim and run
    claimed = worker._claim_job()
    assert claimed is not None
    await worker._execute_job(claimed)
    
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        # Execution should be interrupted due to timeout, so exit_code is -1
        assert db_job.exit_code == -1
        assert "exceeded timeout" in db_job.last_error

@pytest.mark.asyncio
async def test_worker_graceful_shutdown():
    # Enqueue job
    job = QueueService.enqueue("echo graceful")
    worker = Worker(worker_id="test_worker_shutdown")
    
    claimed = worker._claim_job()
    assert claimed is not None
    
    # Simulate worker stopping: release active job back to pending
    worker._release_job(claimed)
    
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        assert db_job.state == JobState.PENDING.value
        assert db_job.worker_id is None
        assert db_job.attempts == 0  # rolled back
