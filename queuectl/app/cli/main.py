import asyncio
import typer
from typing import Optional
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, BarColumn, TextColumn
from rich import box

from app.database import init_db
from app.services.queue_service import QueueService
from app.config.config_service import ConfigService
from app.workers.worker import Worker
from app.workers.manager import start_workers, stop_workers, get_running_workers
from app.models import JobState, JobPriority
from app.utils.logger import queue_logger

# Initialize CLI app and Rich Console
app = typer.Typer(
    name="queuectl",
    help="Production-grade CLI-based background job queue system.",
    no_args_is_help=True
)

# Sub-command groups
worker_app = typer.Typer(name="worker", help="Manage background workers.", no_args_is_help=True)
dlq_app = typer.Typer(name="dlq", help="Manage the Dead Letter Queue (DLQ).", no_args_is_help=True)
config_app = typer.Typer(name="config", help="Manage queue configuration settings.", no_args_is_help=True)

app.add_typer(worker_app)
app.add_typer(dlq_app)
app.add_typer(config_app)

console = Console()

def get_state_color(state: str) -> str:
    """Returns a rich color tag for a given job state."""
    state_lower = state.lower()
    if state_lower == JobState.PENDING.value:
        return "yellow"
    elif state_lower == JobState.RUNNING.value:
        return "bold cyan"
    elif state_lower == JobState.COMPLETED.value:
        return "green"
    elif state_lower == JobState.FAILED.value:
        return "red"
    elif state_lower == JobState.DEAD.value:
        return "bold red"
    return "white"

def get_priority_label(priority: int) -> str:
    """Returns the priority label and color."""
    if priority == JobPriority.LOW.value:
        return "[blue]low[/]"
    elif priority == JobPriority.HIGH.value:
        return "[bold red]high[/]"
    return "[yellow]medium[/]"

# ==============================================================================
# ENQUEUE COMMAND
# ==============================================================================
@app.command(name="enqueue", help="Enqueue a shell command for background execution.")
def enqueue(
    command: str = typer.Argument(..., help="The shell command to execute."),
    priority: str = typer.Option(
        "medium", 
        "--priority", "-p",
        help="Priority of the job: low, medium, high."
    ),
    delay: int = typer.Option(
        0, 
        "--delay", "-d",
        help="Delay execution by N seconds."
    ),
    max_retries: Optional[int] = typer.Option(
        None, 
        "--max-retries", "-r",
        help="Max retries for this job (overrides global configuration)."
    ),
    timeout: int = typer.Option(
        3600, 
        "--timeout", "-t",
        help="Execution timeout limit in seconds."
    )
):
    """
    Enqueues a shell command to be run asynchronously by queuectl workers.
    
    Examples:
    
    queuectl enqueue "echo 'Hello World'" --priority high
    
    queuectl enqueue "python training.py" --delay 60 --timeout 7200
    """
    try:
        job = QueueService.enqueue(
            command=command,
            priority=priority,
            delay_seconds=delay,
            max_retries=max_retries,
            timeout=timeout
        )
        
        # Display success panel
        pri_str = JobPriority(job.priority).to_str()
        panel_content = (
            f"[green]Job successfully enqueued![/]\n\n"
            f"[bold]ID:[/] {job.id}\n"
            f"[bold]Command:[/] {job.command}\n"
            f"[bold]Priority:[/] {get_priority_label(job.priority)}\n"
            f"[bold]Max Retries:[/] {job.max_retries}\n"
            f"[bold]Timeout:[/] {job.timeout}s\n"
            f"[bold]Scheduled for:[/] {job.next_retry_time.strftime('%Y-%m-%d %H:%M:%S UTC')}"
        )
        console.print(Panel(panel_content, border_style="green", box=box.ROUNDED))
    except ValueError as e:
        console.print(f"[bold red]Validation Error:[/] {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/] {e}")
        raise typer.Exit(code=1)

# ==============================================================================
# WORKER COMMANDS
# ==============================================================================
@worker_app.command(name="start", help="Start background worker processes.")
def worker_start(
    count: int = typer.Option(
        3, 
        "--count", "-c", 
        help="Number of background worker processes to spawn."
    )
):
    """
    Spawns background processes to pull and process queued jobs.
    
    Examples:
    
    queuectl worker start --count 3
    """
    if count <= 0:
        console.print("[bold red]Error: Worker count must be greater than 0[/]")
        raise typer.Exit(1)
        
    console.print(f"[yellow]Spawning {count} worker processes...[/]")
    try:
        new_workers = start_workers(count)
        if not new_workers:
            # Check if workers were already running
            active = get_running_workers()
            if active:
                console.print(f"[bold yellow]Workers are already active. Count: {len(active)}[/]")
                return
            console.print("[bold red]Failed to start worker processes.[/]")
            raise typer.Exit(1)

        table = Table(title="Spawned Workers", box=box.ROUNDED, border_style="cyan")
        table.add_column("Worker ID", style="cyan")
        table.add_column("PID", style="magenta")
        table.add_column("Status", style="green")

        for w in new_workers:
            table.add_row(w["worker_id"], str(w["pid"]), "RUNNING")
            
        console.print(table)
        console.print("\n[green]Workers are running in the background. Logs are written to logs/worker.log[/]")
    except Exception as e:
        console.print(f"[bold red]Error starting workers:[/] {e}")
        raise typer.Exit(1)

@worker_app.command(name="stop", help="Stop all background worker processes.")
def worker_stop():
    """
    Stops all active worker processes spawned by start.
    
    Examples:
    
    queuectl worker stop
    """
    console.print("[yellow]Stopping background worker processes...[/]")
    try:
        stopped = stop_workers()
        if stopped > 0:
            console.print(f"[green]Successfully stopped {stopped} worker processes.[/]")
        else:
            console.print("[yellow]No active worker processes found running.[/]")
    except Exception as e:
        console.print(f"[bold red]Error stopping workers:[/] {e}")
        raise typer.Exit(1)

@worker_app.command(name="run", hidden=True)
def worker_run(
    worker_id: str = typer.Option(
        None, 
        "--id", 
        help="Unique identifier for the worker."
    )
):
    """Internal command to run an individual worker process loop."""
    worker = Worker(worker_id=worker_id)
    try:
        asyncio.run(worker.run())
    except KeyboardInterrupt:
        worker.stop()
        console.print(f"[yellow]Worker {worker.worker_id} interrupted via keyboard.[/]")

# ==============================================================================
# STATUS DASHBOARD COMMAND
# ==============================================================================
@app.command(name="status", help="Show system status and overall queue metrics.")
def status():
    """
    Displays current summary metrics of the job queue including states and worker counts.
    
    Examples:
    
    queuectl status
    """
    try:
        metrics = QueueService.get_status_metrics()
        
        # Build Table
        table = Table(box=box.SIMPLE, show_header=False)
        table.add_column("Metric", style="bold white")
        table.add_column("Value", style="cyan")

        table.add_row("Total Jobs", str(metrics["total_jobs"]))
        table.add_row("Pending", f"[yellow]{metrics['pending']}[/]")
        table.add_row("Running", f"[cyan]{metrics['running']}[/]")
        table.add_row("Completed", f"[green]{metrics['completed']}[/]")
        table.add_row("Failed (Retrying)", f"[red]{metrics['failed']}[/]")
        table.add_row("Dead (DLQ)", f"[bold red]{metrics['dead']}[/]")
        table.add_row("Active Workers", str(metrics["active_workers"]))

        # Success rate layout
        success_rate = metrics["success_percent"]
        success_bar = ""
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(bar_width=30, complete_style="green", finished_style="green"),
            TextColumn("[progress.percent]{task.percentage:>3.0f}%"),
            console=console
        ) as progress:
            task = progress.add_task("Success Rate", total=100, completed=success_rate)
            # Render to string by retrieving output is tricky, we can display directly or format:
        
        # Display Dashboard Panel
        panel_title = "[bold magenta]queuectl Status Dashboard[/]"
        console.print()
        console.print(Panel(table, title=panel_title, border_style="magenta", expand=False))
        
        # Print progress bar separately
        console.print(f"[bold white]Success Rate:[/] {success_rate}%")
        
        # List running system PIDs
        active_procs = get_running_workers()
        if active_procs:
            proc_list = ", ".join([f"{w['worker_id']} (PID {w['pid']})" for w in active_procs])
            console.print(f"[bold white]Worker Processes ({len(active_procs)}):[/] {proc_list}")
        else:
            console.print("[bold yellow]No background processes running.[/]")
        console.print()
    except Exception as e:
        console.print(f"[bold red]Error fetching status:[/] {e}")
        raise typer.Exit(1)

# ==============================================================================
# LIST JOBS COMMAND
# ==============================================================================
@app.command(name="list", help="List all jobs or filter by state.")
def list_jobs(
    state: Optional[str] = typer.Option(
        None, 
        "--state", "-s",
        help="Filter jobs by state: pending, running, completed, failed, dead."
    )
):
    """
    Displays details of all jobs in the queue, sorted by priority (highest first) and age (oldest first).
    
    Examples:
    
    queuectl list
    
    queuectl list --state pending
    """
    try:
        jobs = QueueService.list_jobs(state)
        
        if not jobs:
            console.print(f"[yellow]No jobs found matching state '{state or 'any'}'.[/]")
            return

        table = Table(
            title=f"Jobs List ({state or 'All'})", 
            box=box.ROUNDED, 
            border_style="blue",
            show_lines=True
        )
        table.add_column("ID", style="magenta")
        table.add_column("Command", style="white")
        table.add_column("State", style="bold")
        table.add_column("Priority", style="bold")
        table.add_column("Attempts", style="cyan")
        table.add_column("Duration (s)", style="green")
        table.add_column("Exit Code", style="yellow")
        table.add_column("Error", style="red")

        for job in jobs:
            color = get_state_color(job.state)
            duration_str = f"{job.duration:.2f}" if job.duration is not None else "-"
            exit_code_str = str(job.exit_code) if job.exit_code is not None else "-"
            
            # Truncate error message if too long
            error_str = job.last_error or "-"
            if len(error_str) > 40:
                error_str = error_str[:37] + "..."

            # Truncate command if too long
            cmd_str = job.command
            if len(cmd_str) > 30:
                cmd_str = cmd_str[:27] + "..."

            table.add_row(
                str(job.id),
                cmd_str,
                f"[{color}]{job.state}[/]",
                get_priority_label(job.priority),
                f"{job.attempts}/{job.max_retries}",
                duration_str,
                exit_code_str,
                error_str
            )
            
        console.print(table)
    except ValueError as e:
        console.print(f"[bold red]Error:[/] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[bold red]Error listing jobs:[/] {e}")
        raise typer.Exit(1)

# ==============================================================================
# DLQ COMMANDS
# ==============================================================================
@dlq_app.command(name="list", help="List all DEAD jobs in the Dead Letter Queue.")
def dlq_list():
    """
    Lists jobs that have exhausted all retries and are marked as dead.
    
    Examples:
    
    queuectl dlq list
    """
    try:
        jobs = QueueService.get_dlq_jobs()
        if not jobs:
            console.print("[green]Dead Letter Queue is empty![/]")
            return

        table = Table(title="Dead Letter Queue", box=box.ROUNDED, border_style="red", show_lines=True)
        table.add_column("ID", style="magenta")
        table.add_column("Command", style="white")
        table.add_column("Attempts", style="cyan")
        table.add_column("Failed At", style="yellow")
        table.add_column("Last Error", style="red")

        for job in jobs:
            table.add_row(
                str(job.id),
                job.command,
                f"{job.attempts}/{job.max_retries}",
                job.updated_at.strftime('%Y-%m-%d %H:%M:%S UTC'),
                job.last_error or "Unknown failure"
            )
        console.print(table)
    except Exception as e:
        console.print(f"[bold red]Error fetching DLQ:[/] {e}")
        raise typer.Exit(1)

@dlq_app.command(name="retry", help="Retry a DEAD job from the Dead Letter Queue.")
def dlq_retry(
    job_id: int = typer.Argument(..., help="The ID of the dead job to retry.")
):
    """
    Resets the state of a DEAD (or failed) job to PENDING and schedules it for immediate execution.
    
    Examples:
    
    queuectl dlq retry 4
    """
    try:
        job = QueueService.retry_dlq_job(job_id)
        console.print(f"[green]Job {job.id} successfully queued again for retry![/]")
    except ValueError as e:
        console.print(f"[bold red]Error:[/] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/] {e}")
        raise typer.Exit(1)

# ==============================================================================
# CONFIGURATION COMMANDS
# ==============================================================================
@config_app.command(name="set", help="Set a configuration setting.")
def config_set(
    key: str = typer.Argument(..., help="The key to configure: retry_base, max_retries, polling_interval."),
    value: str = typer.Argument(..., help="The new value to assign.")
):
    """
    Updates the database configuration settings.
    
    Examples:
    
    queuectl config set max-retries 5
    
    queuectl config set retry-base 2.5
    
    queuectl config set polling-interval 0.5
    """
    # Standardize inputs (replace hyphens with underscores)
    normalized_key = key.replace("-", "_").lower()
    try:
        ConfigService.seed_defaults()
        ConfigService.set(normalized_key, value)
        console.print(f"[green]Configuration '{key}' updated to '{value}'[/]")
    except ValueError as e:
        console.print(f"[bold red]Validation Error:[/] {e}")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[bold red]Unexpected Error:[/] {e}")
        raise typer.Exit(1)

@config_app.command(name="show", help="Show all configuration settings.")
def config_show():
    """
    Displays the current global system configuration settings.
    
    Examples:
    
    queuectl config show
    """
    try:
        ConfigService.seed_defaults()
        configs = ConfigService.show_all()
        
        table = Table(title="Global Configurations", box=box.ROUNDED, border_style="yellow")
        table.add_column("Configuration Key", style="cyan")
        table.add_column("Value", style="magenta")

        for k, v in configs.items():
            # Format key name back to kebab case for readability
            k_kebab = k.replace("_", "-")
            table.add_row(k_kebab, v)

        console.print(table)
    except Exception as e:
        console.print(f"[bold red]Error fetching configs:[/] {e}")
        raise typer.Exit(1)

if __name__ == "__main__":
    init_db()
    app()
