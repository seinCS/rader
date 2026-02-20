from __future__ import annotations

from run import setup_logging
from uway_monitor.config import load_config
from uway_monitor.monitor import UwayMonitor


if __name__ == "__main__":
    config = load_config()
    setup_logging(config.log_level)

    monitor = UwayMonitor(config)
    try:
        monitor.run_once()
    finally:
        monitor.close()
