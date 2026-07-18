import pytest
from app.services.queue_service import QueueService
from app.workers.worker import Worker
from app.models import JobState, Job
from app.database import get_db

@pytest.mark.asyncio
async def test_dlq_transition_after_exhaustion():
    # Enqueue job with max_retries = 1 (meaning it only runs once)
    job = QueueService.enqueue("exit 123", max_retries=1)
    worker = Worker(worker_id="test_dlq_worker")
    
    # Run once
    claimed = worker._claim_job()
    assert claimed is not None
    await worker._execute_job(claimed)
    
    # Check DB - state should be DEAD
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        assert db_job.state == JobState.DEAD.value
        assert db_job.attempts == 1
        assert db_job.max_retries == 1
        assert "exit 123" in db_job.command
        assert db_job.exit_code == 123
        assert db_job.next_retry_time is None

    # Check DLQ list
    dlq_jobs = QueueService.get_dlq_jobs()
    assert len(dlq_jobs) == 1
    assert dlq_jobs[0].id == job.id

def test_dlq_retry_reset():
    # Enqueue a dead job manually
    job = QueueService.enqueue("exit 1", max_retries=2)
    with get_db() as db:
        db_job = db.query(Job).filter(Job.id == job.id).first()
        db_job.state = JobState.DEAD.value
        db_job.attempts = 2
        db_job.exit_code = 1
        db_job.last_error = "Execution failed"
        db_job.output = "Error logs"
        db.commit()

    # Retry job from DLQ
    retried_job = QueueService.retry_dlq_job(job.id)
    assert retried_job.state == JobState.PENDING.value
    assert retried_job.attempts == 0
    assert retried_job.exit_code is None
    assert retried_job.last_error is None
    assert retried_job.output is None
    assert retried_job.next_retry_time is not None

    # Check DLQ list - should be empty now
    dlq_jobs = QueueService.get_dlq_jobs()
    assert len(dlq_jobs) == 0

def test_retry_non_dead_job_fails():
    job = QueueService.enqueue("echo hello")
    with pytest.raises(ValueError, match="cannot retry unless failed or dead"):
        QueueService.retry_dlq_job(job.id)
