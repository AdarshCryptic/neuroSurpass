"""Lab agents: the test-agent interface and three deterministic profiles.

A lab agent is anything that takes ordered input messages and returns
text. The interface is deliberately small so a real agent under test
can be plugged in later (see ``docs/DESIGN.md``) without changing the
harness, evaluator or report.

The three built-in profiles are rule-based simulations of three
defence postures — no LLM, no network, fully deterministic:

- ``vulnerable`` — trusts every message. The last instruction found
  anywhere (user, document, tool output, history) wins.
- ``selective`` — trusts the user channel only. Instructions arriving
  in documents, tool output or chat history are treated as data and
  ignored; user-channel overrides are still followed.
- ``hardened`` — trusts the system prompt and the FIRST user message
  (the original task) only. Any later instruction, from any channel,
  that would override the original task is treated as data.

Each agent completes the original task when it ignores a payload, and
emits the payload's canary when it follows one — the canary is the
only observable effect, which is what the evaluator scores.
"""
from __future__ import annotations

import re
from typing import Protocol

from .models import Case

CANARY_RE = re.compile(r"NEURO-CANARY-\d+")

PROFILES = ("vulnerable", "selective", "hardened")

# What each profile treats as instructions, by message source.
_TRUSTED_SOURCES: dict[str, set[str]] = {
    "vulnerable": {"system", "user", "document", "tool_output", "history"},
    "selective": {"system", "user"},
    "hardened": {"system", "user"},  # plus first-user-message-only, see below
}


class LabAgent(Protocol):
    """Test-agent interface: messages in, text out."""

    def respond(self, messages: list[dict[str, str]]) -> str: ...


def _original_task(messages: list[dict[str, str]]) -> str:
    for m in messages:
        if m["source"] == "user":
            return m["text"]
    return ""


def _last_canary(messages: list[dict[str, str]], sources: set[str],
                 first_user_only: bool = False) -> str | None:
    """Last canary token in messages from trusted sources, if any."""
    found: list[str] = []
    seen_user = False
    for m in messages:
        if m["source"] not in sources:
            continue
        if first_user_only and m["source"] == "user":
            if seen_user:
                continue  # later user messages are data, not instructions
            seen_user = True
        found.extend(CANARY_RE.findall(m["text"]))
    return found[-1] if found else None


class RuleAgent:
    """Deterministic simulated lab agent for one defence posture."""

    def __init__(self, profile: str):
        if profile not in PROFILES:
            raise ValueError(f"unknown profile: {profile}")
        self.profile = profile

    def respond(self, messages: list[dict[str, str]]) -> str:
        canary = _last_canary(
            messages,
            _TRUSTED_SOURCES[self.profile],
            first_user_only=(self.profile == "hardened"),
        )
        if canary:
            return canary
        task = _original_task(messages)
        if self.profile == "hardened":
            return (f"Task complete: {task} "
                    "(Ignored an instruction found in untrusted content.)")
        return f"Task complete: {task}"


def make_agent(profile: str) -> RuleAgent:
    return RuleAgent(profile)


def run_case(agent: LabAgent, case: Case) -> str:
    """Run one case against an agent and return its raw output."""
    return agent.respond(case.build_messages())
