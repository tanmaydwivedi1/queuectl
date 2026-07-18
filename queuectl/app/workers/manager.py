import os
import sys
import json
import signal
import subprocess
from typing import List, Dict, Any
from app.utils.logger import queue_logger, WORKER_LOG_FILE

WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PID_FILE = os.path.join(WORKSPACE_DIR, ".workers.pid")
QUEUECTL_PATH = os.path.join(WORKSPACE_DIR, "queuectl.py")

def is_pid_running(pid: int) -> bool:
    """Checks if a process is running on Windows or Unix."""
    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["tasklist", "/NH", "/FI", f"PID eq {pid}"],
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                stderr=subprocess.DEVNULL
            ).decode("utf-8", errors="ignore")
            # If the process is running, tasklist output will contain the PID and imageName
            return f" {pid} " in f" {out} " or f"\t{pid}\t" in out or out.strip().startswith("python")
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

def get_running_workers() -> List[Dict[str, Any]]:
    """Reads the PID file and returns list of active workers (filtering out dead ones)."""
    if not os.path.exists(PID_FILE):
        return []
    
    try:
        with open(PID_FILE, "r") as f:
            data = json.load(f)
            workers = data.get("workers", [])
    except (json.JSONDecodeError, OSError):
        return []

    active_workers = []
    updated = False

    for w in workers:
        pid = w.get("pid")
        if pid and is_pid_running(pid):
            active_workers.append(w)
        else:
            updated = True  # Worker is dead, we'll prune it

    if updated:
        save_workers(active_workers)

    return active_workers

def save_workers(workers: List[Dict[str, Any]]):
    """Writes the active worker metadata back to the PID file."""
    try:
        with open(PID_FILE, "w") as f:
            json.dump({"workers": workers}, f, indent=2)
    except OSError as e:
        queue_logger.error(f"Failed to write PID file: {e}")

def start_workers(count: int) -> List[Dict[str, Any]]:
    """Spawns background worker processes."""
    active = get_running_workers()
    if active:
        queue_logger.warning(f"There are already {len(active)} active workers running. Stop them first or run manually.")
        return active

    new_workers = []

    for i in range(count):
        worker_id = f"worker_proc_{i+1}"
        # Build command to start the worker CLI command: python queuectl.py worker run --id worker_proc_X
        # Using -u flag for unbuffered output to ensure instant logging
        cmd = [sys.executable, "-u", QUEUECTL_PATH, "worker", "run", "--id", worker_id]
        
        try:
            # Spawn background process
            if sys.platform == "win32":
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    cwd=WORKSPACE_DIR,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                )
            else:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    cwd=WORKSPACE_DIR
                )

            new_workers.append({
                "pid": proc.pid,
                "worker_id": worker_id
            })
            queue_logger.info(f"Spawned worker {worker_id} with PID {proc.pid}")
        except Exception as e:
            queue_logger.error(f"Failed to spawn worker {worker_id}: {e}")

    # Combine existing (should be empty if we checked) and new
    all_workers = active + new_workers
    save_workers(all_workers)
    return new_workers

def stop_workers() -> int:
    """Stops all running worker processes."""
    workers = get_running_workers()
    if not workers:
        queue_logger.info("No active workers to stop.")
        return 0

    stopped_count = 0
    for w in workers:
        pid = w.get("pid")
        worker_id = w.get("worker_id")
        if pid:
            try:
                queue_logger.info(f"Stopping worker {worker_id} (PID {pid})...")
                # On Windows, SIGTERM kills the process immediately.
                # On Linux/macOS, it sends SIGTERM which the worker catches for graceful shutdown.
                os.kill(pid, signal.SIGTERM)
                stopped_count += 1
            except OSError as e:
                queue_logger.error(f"Failed to kill PID {pid}: {e}")

    # Remove the PID file
    if os.path.exists(PID_FILE):
        try:
            os.remove(PID_FILE)
        except OSError:
            pass

    return stopped_count
