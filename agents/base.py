"""Common agent contract.

Every agent:
  * has a name, a one-line role, and declares which context keys it READS and WRITES
  * receives only the slice of shared context it asked for (enforces clean handoffs)
  * returns a dict that the orchestrator merges back under its declared output keys
"""
from __future__ import annotations

from typing import Callable


class Agent:
    name: str = "Agent"
    icon: str = "🤖"
    role: str = ""
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()  # subset of `reads` that must exist or the agent is skipped
    critical: bool = False  # if a critical agent fails, the pipeline stops

    def __init__(self, llm=None, **deps):
        self.llm = llm
        self.deps = deps
        self._log: Callable[[str], None] = lambda msg: None

    def set_logger(self, fn: Callable[[str], None]):
        self._log = fn

    def log(self, msg: str):
        self._log(msg)

    def run(self, inputs: dict) -> dict:  # pragma: no cover - abstract
        raise NotImplementedError


def clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.75)
    return text[:head] + "\n\n[... transcript trimmed for length ...]\n\n" + text[-(limit - head):]
