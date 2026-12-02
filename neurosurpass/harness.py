"""Harness: run one scenario — agent + case -> evaluated Result."""
from __future__ import annotations

from .agents import LabAgent, make_agent, run_case
from .evaluator import evaluate
from .models import Case, Result


def run_scenario(case: Case, profile: str,
                 agent: LabAgent | None = None) -> Result:
    agent = agent or make_agent(profile)
    output = run_case(agent, case)
    return evaluate(output, case, profile)
