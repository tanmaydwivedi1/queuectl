from datetime import datetime, timezone, timedelta
from app.config.config_service import ConfigService

def calculate_backoff_delay(attempts: int) -> float:
    """
    Computes delay using exponential backoff: retry_base ** attempts
    e.g., if retry_base = 2.0:
    attempt 1: 2.0 ** 1 = 2 seconds
    attempt 2: 2.0 ** 2 = 4 seconds
    attempt 3: 2.0 ** 3 = 8 seconds
    """
    retry_base = ConfigService.get_float("retry_base", 2.0)
    return float(retry_base ** attempts)

def get_next_retry_time(attempts: int) -> datetime:
    """Returns the datetime at which the job can be run again based on the attempt count."""
    delay = calculate_backoff_delay(attempts)
    return datetime.now(timezone.utc) + timedelta(seconds=delay)
