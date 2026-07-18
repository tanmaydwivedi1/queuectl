from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
from sqlalchemy import func
from app.database import get_db, init_db
from app.models import Job, JobState, JobPriority
from app.config.config_service import ConfigService
from app.utils.logger import queue_logger

class QueueService:
    @staticmethod
    def enqueue(
        command: str,
        priority: str = "medium",
        delay_seconds: int = 0,
        max_retries: Optional[int] = None,
        timeout: int = 3600
    ) -> Job:
        """Enqueues a new background job."""
        if not command.strip():
            raise ValueError("Command cannot be empty")

        init_db()  # Ensure DB and tables exist
        ConfigService.seed_defaults()  # Ensure defaults exist

        # Parse priority
        pri_enum = JobPriority.from_str(priority)

        # Resolve max retries from config if not provided
        if max_retries is None:
            max_retries = ConfigService.get_int("max_retries", 3)

        if max_retries < 0:
            raise ValueError("Max retries cannot be negative")

        if timeout <= 0:
            raise ValueError("Timeout must be a positive integer")

        # Calculate run schedule (delay_seconds support)
        now = datetime.now(timezone.utc)
        next_run = now + timedelta(seconds=delay_seconds) if delay_seconds > 0 else now

        new_job = Job(
            command=command,
            state=JobState.PENDING.value,
            priority=pri_enum.value,
            attempts=0,
            max_retries=max_retries,
            created_at=now,
            updated_at=now,
            next_retry_time=next_run,
            timeout=timeout
        )

        with get_db() as db:
            db.add(new_job)
            db.commit()
            db.expunge(new_job)
            
        queue_logger.info(
            f"Enqueued job {new_job.id}: command='{command}', priority={priority}, "
            f"delay={delay_seconds}s, max_retries={max_retries}, timeout={timeout}s"
        )
        return new_job

    @staticmethod
    def list_jobs(state: Optional[str] = None) -> List[Job]:
        """Lists jobs, optionally filtering by state. Ordered by priority DESC and created_at ASC."""
        init_db()
        with get_db() as db:
            query = db.query(Job)
            if state:
                # Validate state
                try:
                    state_val = JobState(state.lower()).value
                    query = query.filter(Job.state == state_val)
                except ValueError:
                    raise ValueError(f"Invalid state filter: {state}. Choose from pending, running, completed, failed, dead")
            
            # Highest priority first, oldest first
            return query.order_by(Job.priority.desc(), Job.created_at.asc()).all()

    @staticmethod
    def get_dlq_jobs() -> List[Job]:
        """Gets dead letter queue jobs."""
        init_db()
        with get_db() as db:
            return db.query(Job).filter(Job.state == JobState.DEAD.value).order_by(Job.updated_at.desc()).all()

    @staticmethod
    def retry_dlq_job(job_id: int) -> Job:
        """Moves a DEAD (or failed) job back to the active pending queue."""
        init_db()
        with get_db() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job with ID {job_id} not found")
            
            if job.state not in (JobState.DEAD.value, JobState.FAILED.value):
                raise ValueError(f"Job {job_id} is in '{job.state}' state, cannot retry unless failed or dead")

            # Reset job state
            job.state = JobState.PENDING.value
            job.attempts = 0
            job.next_retry_time = datetime.now(timezone.utc)
            job.worker_id = None
            job.exit_code = None
            job.last_error = None
            job.output = None
            job.duration = None
            job.updated_at = datetime.now(timezone.utc)
            
            db.commit()
            db.expunge(job)
            
        queue_logger.info(f"Retried job {job_id} from DLQ")
        return job

    @staticmethod
    def get_status_metrics() -> Dict[str, Any]:
        """Computes system metrics."""
        init_db()
        with get_db() as db:
            # Query counts grouped by state
            counts = db.query(Job.state, func.count(Job.id)).group_by(Job.state).all()
            counts_dict = {state.value: 0 for state in JobState}
            for state, count in counts:
                counts_dict[state] = count

            total_jobs = sum(counts_dict.values())
            pending = counts_dict.get(JobState.PENDING.value, 0)
            running = counts_dict.get(JobState.RUNNING.value, 0)
            completed = counts_dict.get(JobState.COMPLETED.value, 0)
            failed = counts_dict.get(JobState.FAILED.value, 0)
            dead = counts_dict.get(JobState.DEAD.value, 0)

            # Success %: completed / (completed + failed + dead) * 100
            denom = completed + failed + dead
            success_pct = (completed / denom * 100.0) if denom > 0 else 0.0

            # Count active worker processes
            active_workers_query = db.query(func.count(func.distinct(Job.worker_id)))\
                .filter(Job.state == JobState.RUNNING.value)\
                .scalar()
            active_workers = active_workers_query if active_workers_query else 0

            return {
                "total_jobs": total_jobs,
                "pending": pending,
                "running": running,
                "completed": completed,
                "failed": failed,
                "dead": dead,
                "success_percent": round(success_pct, 2),
                "active_workers": active_workers
            }
