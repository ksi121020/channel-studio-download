"""실행 기록을 logs 폴더에 남긴다."""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path


def setup(log_dir: Path, name: str = "run") -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("firstcall")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    file_handler = logging.FileHandler(
        log_dir / f"{datetime.now():%Y-%m}-{name}.log", encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    logger.addHandler(stream)
    return logger


def get() -> logging.Logger:
    return logging.getLogger("firstcall")
