"""Run with: python -m app.worker"""
import logging
import signal

import redis as redis_lib

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.jobs import process_one

running = True


def stop(*_):
    global running
    running = False                     # finish the current job, then exit (graceful shutdown)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis = redis_lib.Redis.from_url(settings.redis_url)
    sessionmaker = make_sessionmaker(make_engine(settings.database_url))
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    logging.info("worker started")
    while running:
        process_one(redis, sessionmaker, settings.refund_auto_limit, timeout=2)


if __name__ == "__main__":
    main()
