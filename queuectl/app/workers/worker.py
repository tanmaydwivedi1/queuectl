import asyncio
import os
import socket
import sys
import time
import uuid
import signal
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import text
from app.database import get_db, get_immediate_db, init_db
from app.models import Job, JobState
from app.config.config_service import ConfigService
from app.retry.backoff import get_next_retry_time
from app.utils.logger import worker_logger

class Worker:
    def __init__(self, worker_id: Optional[str] = None):
        hostname = socket.gethostname()
        pid = os.getpid()
        self.worker_id = worker_id or f"worker_{hostname}_{pid}_{uuid.uuid4().hex[:8]}"
        self.running = False
        self.current_job: Optional[Job] = None
        self._current_task: Optional[asyncio.Task] = None

    def stop(self):
        """Signals the worker to stop processing new jobs."""
        worker_logger.info(f"Worker {self.worker_id} shutdown signal received.")
        self.running = False
        if self._current_task:
            self._current_task.cancel()

    async def run(self):
        """Starts the worker poll-execute loop."""
        init_db()
        ConfigService.seed_defaults()
        self.running = True
        worker_logger.info(f"Worker {self.worker_id} started. Polling for jobs...")

        # Platform-independent signal handling where possible
        if sys.platform != "win32":
            try:
                loop = asyncio.get_running_loop()
                for sig in (signal.SIGINT, signal.SIGTERM):
                    loop.add_signal_handler(sig, self.stop)
            except NotImplementedError:
                pass

        try:
            while self.running:
                # Retrieve polling interval from config
                polling_interval = ConfigService.get_float("polling_interval", 1.0)
                
                # Attempt to claim a job atomically
                job = self._claim_job()
                
                if job:
                    worker_logger.info(f"Worker {self.worker_id} claimed Job {job.id}: '{job.command}'")
                    self.current_job = job
                    
                    # Execute the job asynchronously
                    self._current_task = asyncio.create_task(self._execute_job(job))
                    try:
                        await self._current_task
                    except asyncio.CancelledError:
                        worker_logger.warning(f"Job {job.id} execution was cancelled due to worker shutdown.")
                        self._release_job(job)
                    finally:
                        self.current_job = None
                        self._current_task = None
                else:
                    # Sleep for the polling interval if no jobs available
                    await asyncio.sleep(polling_interval)
        except Exception as e:
            worker_logger.exception(f"Unexpected error in worker {self.worker_id} loop: {e}")
        finally:
            self.running = False
            worker_logger.info(f"Worker {self.worker_id} stopped.")

    def _claim_job(self) -> Optional[Job]:
        """Atomically claim the next pending/eligible job using an IMMEDIATE database transaction."""
        now = datetime.now(timezone.utc)
        try:
            # get_immediate_db executes "BEGIN IMMEDIATE" to locks SQLite for write concurrency
            with get_immediate_db() as db:
                job = (
                    db.query(Job)
                    .filter(
                        Job.state == JobState.PENDING.value,
                        (Job.next_retry_time == None) | (Job.next_retry_time <= now)
                    )
                    .order_by(Job.priority.desc(), Job.created_at.asc())
                    .first()
                )
                if job:
                    job.state = JobState.RUNNING.value
                    job.worker_id = self.worker_id
                    job.attempts += 1
                    job.updated_at = now
                    # Saving changes commits and releases the lock
                    db.commit()
                    # Detach job from session so we can use it outside the transaction
                    db.expunge(job)
                    return job
        except Exception as e:
            # In case of busy database or locked tables, we log and return None to retry later
            worker_logger.debug(f"Database access busy or locked: {e}")
            return None
        return None

    def _release_job(self, job: Job):
        """Reverts a running job back to PENDING, e.g. during worker cancellation/shutdown."""
        try:
            with get_db() as db:
                db_job = db.query(Job).filter(Job.id == job.id).first()
                if db_job and db_job.state == JobState.RUNNING.value:
                    db_job.state = JobState.PENDING.value
                    db_job.worker_id = None
                    # Rollback attempt count so the failure isn't penalised
                    db_job.attempts = max(0, db_job.attempts - 1)
                    db_job.updated_at = datetime.now(timezone.utc)
                    db.commit()
                    worker_logger.info(f"Job {job.id} released back to pending.")
        except Exception as e:
            worker_logger.error(f"Failed to release job {job.id} back to pending: {e}")

    async def _execute_job(self, job: Job):
        """Executes the command and records outcome details in the database."""
        start_time = time.perf_counter()
        exit_code: Optional[int] = None
        stdout = ""
        stderr = ""
        last_error: Optional[str] = None
        
        try:
            # Start process shell execution
            process = await asyncio.create_subprocess_shell(
                job.command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            # Wait for execution with timeout
            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=float(job.timeout)
                )
                exit_code = process.returncode
                stdout = stdout_bytes.decode("utf-8", errors="replace")
                stderr = stderr_bytes.decode("utf-8", errors="replace")
            except asyncio.TimeoutError:
                # Handle execution timeout: terminate process
                worker_logger.warning(f"Job {job.id} execution timed out (limit: {job.timeout}s). Killing process...")
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                # Gather residual outputs
                stdout_bytes, stderr_bytes = await process.communicate()
                stdout = stdout_bytes.decode("utf-8", errors="replace")
                stderr = stderr_bytes.decode("utf-8", errors="replace")
                exit_code = -1
                last_error = f"Execution exceeded timeout of {job.timeout} seconds"
        except Exception as e:
            exit_code = -2
            last_error = str(e)
            worker_logger.exception(f"Exception raised while launching job {job.id}: {e}")

        duration = time.perf_counter() - start_time
        output_combined = (stdout + "\n" + stderr).strip()

        # Update database with job execution result
        self._save_execution_result(job.id, exit_code, output_combined, last_error, duration)

    def _save_execution_result(
        self, 
        job_id: int, 
        exit_code: Optional[int], 
        output: str, 
        last_error: Optional[str], 
        duration: float
    ):
        """Persists the execution result and computes retry/DLQ states."""
        with get_db() as db:
            db_job = db.query(Job).filter(Job.id == job_id).first()
            if not db_job:
                worker_logger.error(f"Job {job_id} not found in DB during execution update.")
                return

            db_job.exit_code = exit_code
            db_job.output = output
            db_job.duration = duration
            db_job.updated_at = datetime.now(timezone.utc)

            # Check if successful (exit_code == 0)
            if exit_code == 0:
                db_job.state = JobState.COMPLETED.value
                db_job.last_error = None
                db_job.next_retry_time = None
                worker_logger.info(f"Job {job_id} completed successfully in {duration:.2f}s.")
            else:
                # Failure case
                error_msg = last_error or f"Command exited with non-zero status code: {exit_code}"
                db_job.last_error = error_msg
                
                # Check retry status
                if db_job.attempts < db_job.max_retries:
                    db_job.state = JobState.FAILED.value
                    # Compute exponential backoff time
                    next_retry = get_next_retry_time(db_job.attempts)
                    db_job.next_retry_time = next_retry
                    worker_logger.warning(
                        f"Job {job_id} failed (attempt {db_job.attempts}/{db_job.max_retries}). "
                        f"Retrying at {next_retry.isoformat()}."
                    )
                else:
                    # Move to Dead Letter Queue (DLQ)
                    db_job.state = JobState.DEAD.value
                    db_job.next_retry_time = None
                    worker_logger.error(
                        f"Job {job_id} failed and exhausted all retries ({db_job.attempts}/{db_job.max_retries}). "
                        f"Moved to Dead Letter Queue."
                    )
            db.commit()
