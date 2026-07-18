# queuectl

`queuectl` is a production-grade, lightweight, CLI-based background job queue system built with Python 3.12+, SQLite, SQLAlchemy ORM, Typer, and Rich.

It features concurrency-safe atomic job claiming, configurable exponential backoff retries, a Dead Letter Queue (DLQ), execution timeouts, and an interactive status dashboard.

---

## System Architecture

### Worker Claiming & Execution Flow

```mermaid
flowchart TD
    CLI[queuectl CLI] -->|Enqueue Job| DB[(SQLite Database)]
    
    subgraph Workers [Worker Process Pool]
        W1[Worker 1]
        W2[Worker 2]
        W3[Worker 3]
    end
    
    DB <-->|Atomic Claim: BEGIN IMMEDIATE| W1
    DB <-->|Atomic Claim: BEGIN IMMEDIATE| W2
    DB <-->|Atomic Claim: BEGIN IMMEDIATE| W3
    
    W1 -->|asyncio.subprocess| Exec1(Execute Command)
    W2 -->|asyncio.subprocess| Exec2(Execute Command)
    W3 -->|asyncio.subprocess| Exec3(Execute Command)
    
    Exec1 -->|Update Status / Retry / DLQ| DB
```

---

## Job Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING : queuectl enqueue
    PENDING --> RUNNING : Worker claims job
    RUNNING --> COMPLETED : Command exits 0
    RUNNING --> FAILED : Command exits non-zero & attempts < max_retries
    FAILED --> PENDING : Delay (Exponential Backoff)
    RUNNING --> DEAD : Command exits non-zero & attempts >= max_retries
    DEAD --> PENDING : queuectl dlq retry
    COMPLETED --> [*]
    DEAD --> [*]
```

---

## Database Schema

`queuectl` uses SQLite with **Write-Ahead Logging (WAL)** enabled to support high-performance concurrent reads and writes without blocking.

### 1. `jobs` Table
| Column Name | Type | Description |
| :--- | :--- | :--- |
| `id` | `INTEGER` (PK) | Auto-incrementing identifier. |
| `command` | `TEXT` | The shell command to execute. |
| `state` | `VARCHAR(20)` | `pending`, `running`, `completed`, `failed`, or `dead`. |
| `priority` | `INTEGER` | `0` (Low), `1` (Medium), `2` (High). Higher priorities run first. |
| `attempts` | `INTEGER` | The number of times this job has run. |
| `max_retries` | `INTEGER` | Maximum allowed attempts before marking as `dead`. |
| `created_at` | `DATETIME` | Time the job was enqueued (UTC). |
| `updated_at` | `DATETIME` | Last time the job status changed (UTC). |
| `next_retry_time`| `DATETIME` | Scheduled runtime (used for delays and backoffs). |
| `worker_id` | `VARCHAR(100)` | ID of the worker currently running the job. |
| `exit_code` | `INTEGER` | Exit code returned by the command subprocess. |
| `last_error` | `TEXT` | Error logs/reasons if the job failed or timed out. |
| `output` | `TEXT` | Merged stdout and stderr outputs of the execution. |
| `timeout` | `INTEGER` | Maximum allowed execution time in seconds. |
| `duration` | `FLOAT` | Time taken to run the command in seconds. |

### 2. `config` Table
| Column Name | Type | Description |
| :--- | :--- | :--- |
| `key` | `VARCHAR(100)` (PK) | Configuration setting key (e.g. `max_retries`). |
| `value` | `VARCHAR(255)` | Setting value. |

---

## Features

1. **Atomic Locking**: Uses SQLite transactions (`BEGIN IMMEDIATE`) to guarantee that only one worker process can claim and write-lock a pending job at any time.
2. **Concurrency**: Start multiple parallel background worker processes via the CLI using standard subprocess management.
3. **Exponential Backoff**: When a job fails, the next run is scheduled using $delay = retry\_base^{attempts}$ seconds.
4. **Dead Letter Queue (DLQ)**: Jobs failing more than `max_retries` are stored as `dead`. They can be inspected and manually retried later.
5. **Execution Timeouts**: Terminate runaway or hanging processes using configurable command timeouts.
6. **Graceful Shutdown**: Workers finish their current active job or safely release it back to `PENDING` when receiving termination signals (`SIGINT`/`SIGTERM`).
7. **Job Priority**: Process high-priority tasks first.

---

## Installation

Ensure you have Python 3.12+ installed. Clone the repository and run:

```bash
pip install -r requirements.txt
```

---

## Usage & Commands

```bash
# Display help and usage instructions
python queuectl.py --help
```

### 1. Enqueuing Jobs
Enqueue any shell command.
```bash
# Basic enqueue
python queuectl.py enqueue "echo 'Hello World'"

# Enqueue with high priority, custom timeout, and delay
python queuectl.py enqueue "python long_running_task.py" --priority high --delay 10 --timeout 60
```

### 2. Managing Workers
Run workers in background processes.
```bash
# Start 3 background worker processes
python queuectl.py worker start --count 3

# Stop all background worker processes
python queuectl.py worker stop
```

### 3. Monitoring Queue Status
```bash
# Show metrics dashboard and success rates
python queuectl.py status

# List all jobs in the system
python queuectl.py list

# List only pending jobs
python queuectl.py list --state pending
```

### 4. Managing the Dead Letter Queue (DLQ)
```bash
# List all dead jobs
python queuectl.py dlq list

# Re-schedule a dead job to run again immediately
python queuectl.py dlq retry <job-id>
```

### 5. Managing Configuration Settings
```bash
# View current global settings
python queuectl.py config show

# Set max retries globally to 5
python queuectl.py config set max-retries 5

# Set polling interval to 0.5 seconds
python queuectl.py config set polling-interval 0.5
```

---

## Logging

Logs are automatically stored in the `logs/` directory:
- `logs/worker.log`: Worker claiming actions, process durations, outputs, and failures.
- `logs/queue.log`: General enqueue history and CLI administration logs.

---

## Running Tests

We use `pytest` and `pytest-asyncio` for unit, integration, and parallel concurrency tests.

To run the full suite:
```bash
pytest
```

---

## Design Tradeoffs

- **SQLite**: Using SQLite keeps the system lightweight and setup-free. However, because SQLite locks the entire database file during writes, it is not suitable for extreme-scale throughput (>1000 jobs/sec) compared to Redis or PostgreSQL.
- **Subprocess Shell execution**: We run tasks in a shell (`asyncio.create_subprocess_shell`). This is highly flexible (allows piping, environment variables, scripting), but introduces security risks if raw user inputs are enqueued without escaping.

---

## Future Improvements

1. **Job Progress Callbacks**: Real-time progress percentage tracking for long-running scripts.
2. **Web UI Dashboard**: A lightweight FastAPI-based web frontend to visualize metrics, jobs, and worker logs.
3. **Dockerization**: Provide a Docker Compose file to run the database, CLI, and workers in separate containers.
4. **Command Sanitization**: Strict validation/sanitization layer to prevent shell injection attacks.
