"""Run an async agent from synchronous code (e.g. a backend worker thread).

Works on Python 3.9+ (the original used asyncio.Runner, which only exists in 3.11+).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import sys
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def _run(coro: Coroutine[Any, Any, T], timeout: float | None) -> T:
    # MCP stdio servers are launched as subprocesses; on Windows that needs the
    # Proactor loop (uvicorn --reload can leave the Selector policy installed).
    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()

    async def guarded() -> T:
        if timeout:
            return await asyncio.wait_for(coro, timeout)
        return await coro

    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(guarded())
    finally:
        try:
            # same clean-up asyncio.Runner does: cancel leftovers so MCP subprocesses shut down
            pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            asyncio.set_event_loop(None)
            loop.close()


def run_async(coro: Coroutine[Any, Any, T], timeout: float | None = None) -> T:
    """Run `coro` to completion on a fresh event loop and return its result.

    Safe to call from any plain thread. If the calling thread already has a running
    loop (e.g. you call this from inside an async endpoint) the work is moved to a
    helper thread instead of failing. A timeout cancels the coroutine, which also
    shuts down any MCP server it started.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _run(coro, timeout)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_run, coro, timeout).result()
