"""Scripted chat models for fast offline unit testing."""
from __future__ import annotations
import itertools
from typing import Any
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
_ids = itertools.count(1)

def call(name: str, **args) -> AIMessage:
    return AIMessage(content='', tool_calls=[{'name': name, 'args': args, 'id': f'call_{next(_ids)}', 'type': 'tool_call'}], usage_metadata={'input_tokens': 100, 'output_tokens': 10, 'total_tokens': 110})

def say(text: str) -> AIMessage:
    return AIMessage(content=text, usage_metadata={'input_tokens': 100, 'output_tokens': 20, 'total_tokens': 120})

class ScriptedChatModel(BaseChatModel):
    script: list[Any]
    structured: Any = None
    seen: list[Any] = []
    tool_names: list[str] = []
    cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return 'scripted'

    def bind_tools(self, tools, **kwargs):
        self.tool_names = [getattr(t, 'name', str(t)) for t in tools]
        return self

    def with_structured_output(self, schema, **kwargs):
        return RunnableLambda(lambda _x: schema(**self.structured) if isinstance(self.structured, dict) else self.structured)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.seen.append(list(messages))
        if self.cursor >= len(self.script):
            raise AssertionError('agent asked the model for more turns than the script has')
        msg = self.script[self.cursor]
        self.cursor += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

class WhereAmI:

    def __init__(self):
        self.calls: list[tuple[str, int, str]] = []

    def note(self, who: str):
        import os
        import threading
        self.calls.append((who, os.getpid(), threading.current_thread().name))

class NotingModel(ScriptedChatModel):
    where: Any = None
    who: str = ''

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        if self.where:
            self.where.note(self.who)
        return super()._generate(messages, stop, run_manager, **kw)
