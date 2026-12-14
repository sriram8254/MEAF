"""Builds the Mistral chat model with deterministic settings (temperature=0.0, random_seed=42)
and supports strict Pydantic structured extraction."""
from __future__ import annotations
import os
from typing import Any, TypeVar
from pydantic import BaseModel
from meaf_agents.common.config import env_int, env_str
DEFAULT_MODEL = 'mistral-large-latest'
T = TypeVar('T', bound=BaseModel)

def model_name(role: str | None=None) -> str:
    specific = env_str(f'MEAF_{role.upper()}_MODEL') if role else ''
    return specific or env_str('MISTRAL_MODEL', DEFAULT_MODEL)

def llm_available() -> bool:
    return bool(env_str('MISTRAL_API_KEY'))

def get_chat_model(*, model: str | None=None, temperature: float=0.0) -> Any:
    api_key = os.getenv('MISTRAL_API_KEY')
    if not api_key:
        raise RuntimeError('MISTRAL_API_KEY is not set. Put it in backend/.env (see .env.example).')
    from langchain_mistralai import ChatMistralAI
    from meaf_agents.common.run_callbacks import MistralCallback
    return ChatMistralAI(callbacks=[MistralCallback()], model=model or model_name(), api_key=api_key, temperature=temperature, top_p=1, random_seed=env_int('MISTRAL_RANDOM_SEED', 42))

def ask_structured(schema: type[T], system: str, user: str, *, model: str | None=None) -> T:
    llm = get_chat_model(model=model, temperature=0.0)
    try:
        runner = llm.with_structured_output(schema, method='json_schema')
    except (TypeError, ValueError, NotImplementedError):
        runner = llm.with_structured_output(schema)
    answer = runner.invoke([('system', system), ('human', user)])
    return answer if isinstance(answer, schema) else schema.model_validate(answer)
