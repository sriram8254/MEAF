"""Thin wrapper around the `laya` package (ConvAI Innovations' System 1 decision engine)."""
from __future__ import annotations
import os
import threading
from pathlib import Path
from typing import Any, Protocol
from meaf_agents.common.config import BACKEND_DIR, env_bool, env_str
from meaf_agents.common.run_logging import event, operation
DEFAULT_CALIBRATION_DIR = BACKEND_DIR / 'laya_calibration'

class TypedPredictor(Protocol):

    def available(self) -> bool:
        ...

    def predict(self, state: str, questions: dict[str, dict]) -> dict[str, dict]:
        ...

def calibration_dir() -> Path:
    return Path(env_str('LAYA_CALIBRATION_DIR') or DEFAULT_CALIBRATION_DIR)

class LayaAdapter:

    def __init__(self) -> None:
        self._agent: Any = None
        self._tried = False
        self._error: str | None = None
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return env_bool('LAYA_ENABLED', False)

    @property
    def error(self) -> str | None:
        return self._error

    def calibrated(self) -> bool:
        d = calibration_dir()
        return d.is_dir() and any(d.iterdir())

    def available(self) -> bool:
        if not self.enabled:
            return False
        if env_bool('LAYA_REQUIRE_CALIBRATION', True) and (not self.calibrated()):
            self._error = f'Laya is enabled but no calibration was found in {calibration_dir()}. Run: uv run python -m meaf_agents.decisions.calibrate'
            return False
        return self._load() is not None

    def _load(self) -> Any:
        with self._lock:
            if self._tried:
                return self._agent
            self._tried = True
            event('LAYA_LOAD_START', {'model': env_str('LAYA_MODEL') or 'default', 'device': env_str('LAYA_DEVICE') or 'default'})
            os.environ.setdefault('USE_TF', '0')
            try:
                import laya
                model = env_str('LAYA_MODEL')
                kwargs = {'device': env_str('LAYA_DEVICE')} if env_str('LAYA_DEVICE') else {}
                try:
                    agent = laya.Agent(model, **kwargs) if model else laya.Agent(**kwargs)
                except TypeError:
                    agent = laya.Agent(model) if model else laya.Agent()
                if self.calibrated():
                    agent.load_calibration(str(calibration_dir()))
                self._agent = agent
                event('LAYA_LOAD_END', {'loaded': True, 'calibrated': self.calibrated(), 'calibration_dir': str(calibration_dir())})
            except Exception as exc:
                self._error = f'Laya could not be loaded ({type(exc).__name__}: {exc})'
                self._agent = None
                event('LAYA_LOAD_ERROR', {'error': self._error})
            return self._agent

    def raw_agent(self) -> Any:
        agent = self._load()
        if agent is None:
            raise RuntimeError(self._error or 'Laya is not available.')
        return agent

    def predict(self, state: str, questions: dict[str, dict]) -> dict[str, dict]:
        agent = self._load()
        if agent is None:
            raise RuntimeError(self._error or 'Laya is not available.')
        with operation('LAYA', {'state': state, 'questions': questions}) as finish:
            result = agent.predict(state, questions)
            finish(result)
        answers = result.get('answers', {}) if isinstance(result, dict) else {}
        return {qid: dict(ans) for qid, ans in answers.items() if isinstance(ans, dict)}
_ADAPTER: TypedPredictor | None = None

def get_adapter() -> TypedPredictor:
    global _ADAPTER
    if _ADAPTER is None:
        _ADAPTER = LayaAdapter()
    return _ADAPTER

def set_adapter(adapter: TypedPredictor | None) -> None:
    global _ADAPTER
    _ADAPTER = adapter
