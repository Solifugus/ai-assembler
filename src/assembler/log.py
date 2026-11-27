"""Logging: time, then a short description, then details. Practical, not verbose."""

import logging
import sys

FORMAT = "%(asctime)s %(levelname)s %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"


def configure(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=FORMAT, datefmt=DATEFMT, stream=sys.stderr)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get(name: str) -> logging.Logger:
    return logging.getLogger(name)
