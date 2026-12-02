'''Record visible Mistral messages and tool activity.'''
from __future__ import annotations

import threading
import time

from langchain_core.callbacks import BaseCallbackHandler

from meaf_agents.common.run_logging import (
    current_run,
    current_stage,
)


class _Callback(BaseCallbackHandler):
    def __init__(self):
        self.run = current_run()
        self.stage = current_stage()
        self.started = {}
        self.lock = threading.Lock()

    def start(self, kind, run_id, data):
        with self.lock:
            self.started[str(run_id)] = (
                time.perf_counter()
            )

        if self.run:
            self.run.emit(
                kind + "_REQUEST",
                data,
                stage=self.stage,
                call_id=str(run_id),
            )

    def end(self, kind, run_id, data):
        with self.lock:
            started = self.started.pop(
                str(run_id), None
            )

        if self.run:
            self.run.emit(
                kind,
                {
                    "details": data,
                    "duration_seconds": (
                        time.perf_counter() - started
                        if started
                        else None
                    ),
                },
                stage=self.stage,
                call_id=str(run_id),
            )


class MistralCallback(_Callback):
    def on_chat_model_start(
        self,
        serialized,
        messages,
        *,
        run_id,
        **kwargs,
    ):
        self.start(
            "MISTRAL",
            run_id,
            {
                "model": serialized,
                "messages": messages,
                "invocation_params": kwargs.get(
                    "invocation_params"
                ),
            },
        )

    def on_llm_start(
        self,
        serialized,
        prompts,
        *,
        run_id,
        **kwargs,
    ):
        self.start(
            "MISTRAL",
            run_id,
            {
                "model": serialized,
                "prompts": prompts,
            },
        )

    def on_llm_end(
        self,
        response,
        *,
        run_id,
        **kwargs,
    ):
        self.end(
            "MISTRAL_RESPONSE",
            run_id,
            response,
        )

    def on_llm_error(
        self,
        error,
        *,
        run_id,
        **kwargs,
    ):
        self.end(
            "MISTRAL_ERROR",
            run_id,
            {
                "type": type(error).__name__,
                "error": str(error),
            },
        )


class ToolCallback(_Callback):
    def on_tool_start(
        self,
        serialized,
        input_str,
        *,
        run_id,
        **kwargs,
    ):
        self.start(
            "MCP_TOOL",
            run_id,
            {
                "tool": (
                    serialized or {}
                ).get("name"),
                "inputs": kwargs.get(
                    "inputs", input_str
                ),
            },
        )

    def on_tool_end(
        self,
        output,
        *,
        run_id,
        **kwargs,
    ):
        self.end(
            "MCP_TOOL_RESPONSE",
            run_id,
            output,
        )

    def on_tool_error(
        self,
        error,
        *,
        run_id,
        **kwargs,
    ):
        self.end(
            "MCP_TOOL_ERROR",
            run_id,
            {
                "type": type(error).__name__,
                "error": str(error),
            },
        )
