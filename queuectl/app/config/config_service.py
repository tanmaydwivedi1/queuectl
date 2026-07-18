from typing import Any, Dict, Optional
from app.database import get_db
from app.models import ConfigItem
from app.utils.logger import queue_logger

# Define default configuration items
DEFAULT_CONFIGS: Dict[str, str] = {
    "retry_base": "2.0",
    "max_retries": "3",
    "polling_interval": "1.0",
}

class ConfigService:
    @staticmethod
    def seed_defaults():
        """Seeds default configurations if they don't already exist in the database."""
        with get_db() as db:
            for key, val in DEFAULT_CONFIGS.items():
                existing = db.query(ConfigItem).filter(ConfigItem.key == key).first()
                if not existing:
                    db.add(ConfigItem(key=key, value=val))
            db.commit()

    @staticmethod
    def get(key: str) -> Optional[str]:
        """Gets a configuration value by key."""
        with get_db() as db:
            item = db.query(ConfigItem).filter(ConfigItem.key == key).first()
            if item:
                return item.value
            return DEFAULT_CONFIGS.get(key)

    @staticmethod
    def get_float(key: str, default: float) -> float:
        val = ConfigService.get(key)
        if val is not None:
            try:
                return float(val)
            except ValueError:
                queue_logger.warning(f"Configuration {key} with value '{val}' is not a float. Using default: {default}")
        return default

    @staticmethod
    def get_int(key: str, default: int) -> int:
        val = ConfigService.get(key)
        if val is not None:
            try:
                return int(val)
            except ValueError:
                queue_logger.warning(f"Configuration {key} with value '{val}' is not an integer. Using default: {default}")
        return default

    @staticmethod
    def set(key: str, value: Any) -> None:
        """Sets a configuration value."""
        # Validation
        val_str = str(value)
        if key == "retry_base":
            try:
                val_float = float(value)
                if val_float <= 1.0:
                    raise ValueError("retry_base must be greater than 1.0")
            except ValueError as e:
                raise ValueError(f"Invalid retry_base: {e}")
        elif key == "max_retries":
            try:
                val_int = int(value)
                if val_int < 0:
                    raise ValueError("max_retries must be non-negative")
            except ValueError as e:
                raise ValueError(f"Invalid max_retries: {e}")
        elif key == "polling_interval":
            try:
                val_float = float(value)
                if val_float <= 0.05:
                    raise ValueError("polling_interval must be greater than 0.05 seconds")
            except ValueError as e:
                raise ValueError(f"Invalid polling_interval: {e}")
        else:
            raise ValueError(f"Unknown configuration key: {key}")

        with get_db() as db:
            item = db.query(ConfigItem).filter(ConfigItem.key == key).first()
            if item:
                item.value = val_str
            else:
                db.add(ConfigItem(key=key, value=val_str))
            db.commit()
            queue_logger.info(f"Config updated: {key} = {val_str}")

    @staticmethod
    def show_all() -> Dict[str, str]:
        """Returns all configuration items."""
        configs = {}
        with get_db() as db:
            items = db.query(ConfigItem).all()
            # Start with defaults, override with database configs
            for k, v in DEFAULT_CONFIGS.items():
                configs[k] = v
            for item in items:
                configs[item.key] = item.value
        return configs
