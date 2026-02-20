from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from uway_monitor.config import load_config
from uway_monitor.monitor import UwayMonitor


def setup_logging(level: str) -> None:
    os.makedirs("logs", exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        "logs/monitor.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(stream_handler)
    root.addHandler(file_handler)


if __name__ == "__main__":
    config = load_config()
    setup_logging(config.log_level)

    monitor = UwayMonitor(config)
    try:
        monitor.run_forever()
    finally:
        monitor.close()
