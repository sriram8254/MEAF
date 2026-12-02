"""Run an async agent from synchronous code."""
from __future__ import annotations
import asyncio
import concurrent.futures
from contextvars import copy_context
import sys
from typing import Any, Coroutine, TypeVar
T = TypeVar('T')

def _run(coro: Coroutine[Any, Any, T], timeout: float | None) -> T:
    factory = asyncio.ProactorEventLoop if sys.platform == 'win32' else None

    async def guarded() -> T:
        if timeout:
            return await asyncio.wait_for(coro, timeout)
        return await coro
    with asyncio.Runner(loop_factory=factory) as runner:
        return runner.run(guarded())

def run_async(coro: Coroutine[Any, Any, T], timeout: float | None=None) -> T:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _run(coro, timeout)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(copy_context().run, _run, coro, timeout).result()
