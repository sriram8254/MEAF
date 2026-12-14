"""Logs agent sessions cleanly to `session.txt` in the configured logs directory."""
from __future__ import annotations
import json
import re
import time
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4
from langchain_core.callbacks import BaseCallbackHandler
from meaf_agents.common.run_logging import current_run, current_stage

class InvestigationLogger:
    """Writes investigation activity to `session.txt` inside `logs_dir`."""

    def __init__(self, logs_dir: Path):
        self.logs_dir = logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        self.session_id = f'{stamp}-{uuid4().hex[:8]}'
        self._run = current_run()
        self._stage = current_stage()
        self.path = self._run.path if self._run else self.logs_dir / 'session.txt'
        self._lock = Lock()
        self.write('SESSION START')
        self.write('session_id', self.session_id)

    @staticmethod
    def _redact(text: str) -> str:
        patterns = ['(?i)(mistral[_-]?api[_-]?key\\s*[=:]\\s*)([^\\s]+)', '(?i)(api[_-]?key\\s*[=:]\\s*)(sk-[A-Za-z0-9_-]{12,}|[A-Za-z0-9_-]{24,})']
        result = text
        for pattern in patterns:
            result = re.sub(pattern, '\\1[REDACTED]', result)
        return result

    def write(self, title: str, data: object | None=None) -> None:
        if self._run:
            self._run.emit(title, data, stage=self._stage)
            return
        timestamp = datetime.now().isoformat(timespec='seconds')
        with self._lock:
            with self.path.open('a', encoding='utf-8') as f:
                f.write(f'\n[{timestamp}] {title}\n')
                if data is not None:
                    payload = data if isinstance(data, str) else json.dumps(data, indent=2, default=str)
                    f.write(self._redact(payload))
                    f.write('\n')

    def tool_start(self, name: str, arguments: object) -> None:
        self.write(f'TOOL CALL START: {name}', arguments)

    def tool_end(self, name: str, output: str, duration_ms: int, error: str | None=None) -> None:
        self.write(f'TOOL CALL END: {name}', {'duration_ms': duration_ms, 'error': error, 'output': output})

    def agent_message(self, role: str, content: str | None, tool_calls: object | None=None) -> None:
        self.write(f'AGENT MESSAGE: {role}', {'content': content, 'tool_calls': tool_calls or []})

    def close(self, answer: str | None=None) -> None:
        if answer is not None:
            self.write('FINAL ANSWER', answer)
        self.write('SESSION END')

    def text(self) -> str:
        return self.path.read_text(encoding='utf-8', errors='replace')

class ToolCallLogger(BaseCallbackHandler):
    MAX_OUTPUT_CHARS = 20000

    def __init__(self, logger: InvestigationLogger):
        self.logger = logger
        self._started: dict[str, tuple[str, float]] = {}
        self.tool_call_count = 0
        self.called_tools: list[str] = []

    def _key(self, kwargs: dict) -> str:
        return str(kwargs.get('run_id', 'unknown'))

    def on_tool_start(self, serialized: dict[str, Any], input_str: str, **kwargs: Any) -> None:
        name = (serialized or {}).get('name') or 'unknown_tool'
        self.tool_call_count += 1
        self.called_tools.append(name)
        self._started[self._key(kwargs)] = (name, time.perf_counter())
        self.logger.tool_start(f'mcp:{name}', {'inputs': kwargs.get('inputs', input_str)})

    def on_tool_end(self, output: Any, **kwargs: Any) -> None:
        name, started = self._started.pop(self._key(kwargs), ('unknown_tool', time.perf_counter()))
        text = output if isinstance(output, str) else str(output)
        if self.logger._run is None and len(text) > self.MAX_OUTPUT_CHARS:
            text = text[:self.MAX_OUTPUT_CHARS] + f'\n...[truncated {len(text) - self.MAX_OUTPUT_CHARS} chars]'
        self.logger.tool_end(f'mcp:{name}', text, int((time.perf_counter() - started) * 1000))

    def on_tool_error(self, error: BaseException, **kwargs: Any) -> None:
        name, started = self._started.pop(self._key(kwargs), ('unknown_tool', time.perf_counter()))
        self.logger.tool_end(f'mcp:{name}', '', int((time.perf_counter() - started) * 1000), error=str(error))
