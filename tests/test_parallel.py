import asyncio
import pytest
from app.workers.worker import Worker
from app.services.queue_service import QueueService
from app.models import JobState, Job
from app.database import get_db

@pytest.mark.asyncio
async def test_parallel_claims_no_duplicates():
    # Enqueue 10 jobs
    job_ids = [QueueService.enqueue(f"echo parallel_{i}").id for i in range(10)]
    
    # Define a helper function that attempts to claim jobs
    def claim_jobs_for_worker(worker_id):
        worker = Worker(worker_id=worker_id)
        claimed_jobs = []
        # Attempt to claim jobs until there are none left
        while True:
            job = worker._claim_job()
            if not job:
                break
            claimed_jobs.append(job.id)
        return claimed_jobs

    # Create 5 parallel workers running in separate threads to simulate concurrent processes
    workers_count = 5
    tasks = [
        asyncio.to_thread(claim_jobs_for_worker, f"parallel_worker_{i}") 
        for i in range(workers_count)
    ]
    
    # Run all workers concurrently
    results = await asyncio.gather(*tasks)
    
    # Collect all claimed job IDs
    all_claimed_ids = []
    for worker_claimed in results:
        all_claimed_ids.extend(worker_claimed)
        
    # Verify that each job was claimed exactly once (no duplicates)
    assert len(all_claimed_ids) == len(set(all_claimed_ids)), "Duplicate job claims detected!"
    
    # Verify that all 10 jobs were indeed claimed
    assert len(all_claimed_ids) == 10, f"Expected 10 jobs to be claimed, but got {len(all_claimed_ids)}"
    
    # Verify all jobs are now marked as RUNNING in the DB
    with get_db() as db:
        db_jobs = db.query(Job).filter(Job.id.in_(job_ids)).all()
        for db_job in db_jobs:
            assert db_job.state == JobState.RUNNING.value
            assert db_job.worker_id.startswith("parallel_worker_")
