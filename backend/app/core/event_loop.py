"""Uvicorn loop factory compatible with Psycopg's async connections on Windows."""

import asyncio
import sys


def create_event_loop() -> asyncio.AbstractEventLoop:
    # An app factory runs after Uvicorn creates its loop; setting a policy there is too late.
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()
