import asyncio
import threading
import time

WAIT_FOR_FIRST_PAGE = 90  # a browser can take a while to start
WAIT_AFTER_LAST_PAGE = 15  # a reload is over quickly
STEP_SECONDS = 1
PING_SECONDS = 5


class Pages:
    def __init__(self):
        self._open = 0
        self._lock = threading.Lock()

    def arrived(self):
        with self._lock:
            self._open += 1

    def left(self):
        with self._lock:
            self._open -= 1

    @property
    def open(self):
        return self._open


async def presence(pages, ping_seconds=None):
    pages.arrived()
    try:
        while True:
            yield "data: here\n\n"
            await asyncio.sleep(PING_SECONDS if ping_seconds is None else ping_seconds)
    finally:
        pages.left()


def wait_until_unused(in_use, first=WAIT_FOR_FIRST_PAGE, later=WAIT_AFTER_LAST_PAGE, step=STEP_SECONDS, sleep=time.sleep):
    """Counts steps instead of reading the clock, so time asleep isn't counted."""
    left = first
    while left > 0:
        sleep(step)
        left -= step
        if in_use():
            left = later
