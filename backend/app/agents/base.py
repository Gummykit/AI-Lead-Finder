import random
from dataclasses import dataclass
from typing import Protocol, TypeVar

TIn = TypeVar("TIn")
TOut = TypeVar("TOut")


@dataclass
class AgentContext:
    """Carries per-run state shared across the agent pipeline.

    `rng` is seeded once per mission run so the mocked pipeline is
    deterministic-ish for a given mission (same inputs -> similarly shaped
    output) while still varying run to run for different missions.
    """

    mission_run_id: str
    rng: random.Random


class Agent(Protocol[TIn, TOut]):
    name: str

    async def run(self, input: TIn, *, context: AgentContext) -> TOut: ...
