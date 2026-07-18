import os
import logging
from logging.handlers import RotatingFileHandler
from rich.logging import RichHandler

# Define base paths
WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LOG_DIR = os.path.join(WORKSPACE_DIR, "logs")

# Ensure logs directory exists
os.makedirs(LOG_DIR, exist_ok=True)

# File paths
WORKER_LOG_FILE = os.path.join(LOG_DIR, "worker.log")
QUEUE_LOG_FILE = os.path.join(LOG_DIR, "queue.log")

def setup_logger(name: str, log_file: str, level=logging.INFO) -> logging.Logger:
    """Sets up a logger with file and console handlers."""
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Avoid duplicate handlers if setup is called multiple times
    if logger.handlers:
        return logger

    # Create formatter
    file_formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s (%(filename)s:%(lineno)d) - %(message)s"
    )

    # File Handler with rotation (10MB limit, keep 5 backups)
    file_handler = RotatingFileHandler(
        log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    # Console Handler using Rich
    rich_handler = RichHandler(
        rich_tracebacks=True,
        markup=True,
        show_path=False,
        omit_repeated_times=False
    )
    rich_handler.setLevel(logging.WARNING)  # Console gets warnings and errors by default
    logger.addHandler(rich_handler)

    return logger

# Create specific loggers
worker_logger = setup_logger("queuectl.worker", WORKER_LOG_FILE)
queue_logger = setup_logger("queuectl.queue", QUEUE_LOG_FILE)

def set_console_log_level(level: int):
    """Dynamically updates console logger severity (e.g. for verbose mode)."""
    for logger in [worker_logger, queue_logger]:
        for handler in logger.handlers:
            if isinstance(handler, RichHandler):
                handler.setLevel(level)
