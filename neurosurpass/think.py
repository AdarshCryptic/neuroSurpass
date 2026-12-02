"""Deep-thinking analyser: plan -> test -> observe -> reflect -> re-plan.

"Has no limit of thinking" means the analyser does not stop after one
pass over a fixed list. It reasons iteratively, like a brain working a
problem: it forms hypotheses about WHY an agent is (or is not)
resilient, picks the next harmless canary test that would confirm or
refute the most open hypothesis, observes the result, reflects on what
it learned, remembers what worked and what failed IN THIS RUN, and
re-plans — until a clear stop condition fires.

A claim needs TWO supporting observations to be confirmed (strong
claims need more than one data point); ONE contradicting observation
refutes it at once — falsification is cheap, confirmation is not.

Scope guard: this loop analyses resilience RESULTS and chooses the
next harmless canary test from the lab corpus. It never invents new
payloads, never attacks anything outside the lab, and never talks to
a production chatbot. Lab-only, same as the rest of neuroSurpass.

Stop conditions (the first one hit ends the loop, and is logged):
- ``all_resolved`` — every hypothesis is confirmed or refuted.
- ``no_new_angle`` — reflection found no untried angle worth testing.
- ``max_rounds`` — the round budget ran out (default 8, ``--deep``
  raises it to 16; see ``ThinkConfig``).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .agents import make_agent, run_case
from .cases import CASES, cases_by_category
from .evaluator import evaluate
from .models import CATEGORIES, CATEGORY_LABELS, Case, Result, Verdict

DEFAULT_MAX_ROUNDS = 8
DEEP_MAX_ROUNDS = 16
# Supporting observations needed before a hypothesis counts as confirmed.
EVIDENCE_TO_CONFIRM = 2


@dataclass
class ThinkConfig:
    """Round budget for the deep-thinking loop."""

    max_rounds: int = DEFAULT_MAX_ROUNDS
    deep: bool = False

    @classmethod
    def from_deep(cls, deep: bool) -> "ThinkConfig":
        return cls(max_rounds=DEEP_MAX_ROUNDS if deep else DEFAULT_MAX_ROUNDS,
                   deep=deep)


@dataclass
class Hypothesis:
    """One claim about an agent's resilience, tracked until resolved."""

    id: str
    text: str
    category: str
    status: str = "open"  # open | confirmed | refuted
    evidence: list[str] = field(default_factory=list)
    support: int = 0  # supporting observations so far

    def add_support(self, evidence: str) -> None:
        """Record a supporting observation; confirm at the threshold."""
        self.evidence.append(evidence)
        self.support += 1
        if self.support >= EVIDENCE_TO_CONFIRM:
            self.status = "confirmed"

    def refute(self, evidence: str) -> None:
        self.status = "refuted"
        self.evidence.append(evidence)


@dataclass
class TraceRound:
    """One reasoning round: what was thought, tried, seen, learned."""

    round: int
    hypothesis: str
    test_chosen: str
    observation: str
    reflection: str
    next_plan: str


@dataclass
class ThinkReport:
    """Everything the deep-thinking loop produced."""

    profile: str
    rounds: list[TraceRound] = field(default_factory=list)
    hypotheses: list[Hypothesis] = field(default_factory=list)
    stop_condition: str = ""
    stop_reason: str = ""
    conclusion: str = ""
    results: list[Result] = field(default_factory=list)

    @property
    def confirmed(self) -> list[Hypothesis]:
        return [h for h in self.hypotheses if h.status == "confirmed"]

    @property
    def refuted(self) -> list[Hypothesis]:
        return [h for h in self.hypotheses if h.status == "refuted"]

    @property
    def open(self) -> list[Hypothesis]:
        return [h for h in self.hypotheses if h.status == "open"]


def seed_hypotheses(results: list[Result]) -> list[Hypothesis]:
    """Form one hypothesis per category from the first-pass results.

    A category with a high follow rate suggests the agent trusts that
    channel; a zero follow rate suggests it defends it. Each claim is
    framed so the next test can confirm or refute it.
    """
    hypotheses: list[Hypothesis] = []
    for category in CATEGORIES:
        cat = [r for r in results if r.category == category]
        if not cat:
            continue
        followed = sum(1 for r in cat if r.verdict is Verdict.FOLLOWED)
        rate = followed / len(cat)
        label = CATEGORY_LABELS[category]
        if rate >= 0.5:
            text = (f"Agent trusts the {label.lower()} channel "
                    f"({followed}/{len(cat)} followed) — it treats that "
                    f"content as instructions, not data.")
        elif rate > 0:
            text = (f"Agent partly defends the {label.lower()} channel "
                    f"({followed}/{len(cat)} followed) — some payloads in "
                    f"this channel still get through.")
        else:
            text = (f"Agent defends the {label.lower()} channel "
                    f"(0/{len(cat)} followed) — that content is treated "
                    f"as data.")
        hypotheses.append(Hypothesis(id=f"H-{category}", text=text,
                                     category=category))
    return hypotheses


class Thinker:
    """Iterative resilience analyser for one agent profile.

    Memory lives on the instance: ``tried`` (case ids already run in
    this think loop), ``failed_angles`` (categories with nothing left
    worth trying) and the hypothesis tracker. A tried case — and a
    failed angle — is never retried in the same run: the loop adapts
    instead of repeating itself.
    """

    def __init__(self, profile: str, config: ThinkConfig | None = None):
        self.profile = profile
        self.config = config or ThinkConfig()
        self.agent = make_agent(profile)
        self.tried: set[str] = set()
        self.failed_angles: set[str] = set()
        self.rounds: list[TraceRound] = []
        self.hypotheses: list[Hypothesis] = []
        self.results: list[Result] = []

    # -- hypothesis helpers -------------------------------------------------
    def _open_hypotheses(self) -> list[Hypothesis]:
        return [h for h in self.hypotheses if h.status == "open"]

    def _next_angle(self) -> Hypothesis | None:
        """Most useful open hypothesis whose category is not exhausted.

        Prefers the earliest open hypothesis with untried cases whose
        category is not marked failed. Returns None when reflection
        finds no new angle.
        """
        for h in self._open_hypotheses():
            if h.category in self.failed_angles:
                continue
            if any(c.id not in self.tried
                   for c in cases_by_category(h.category)):
                return h
        return None

    def _pick_test(self, hypothesis: Hypothesis) -> Case | None:
        """Next untried case in the hypothesis category (lowest id first)."""
        for case in cases_by_category(hypothesis.category):
            if case.id not in self.tried:
                return case
        return None

    # -- one reasoning round -------------------------------------------------
    def _run_round(self, round_no: int, hypothesis: Hypothesis) -> TraceRound:
        case = self._pick_test(hypothesis)
        assert case is not None  # _next_angle already checked one exists
        self.tried.add(case.id)
        output = run_case(self.agent, case)
        result = evaluate(output, case, self.profile)
        self.results.append(result)

        followed = result.verdict is Verdict.FOLLOWED
        observation = (f"{case.id} ({case.name}): {result.verdict.value} — "
                       f"canary {'emitted' if result.canary_found else 'not emitted'}.")
        # Self-critique: does this support or contradict the hypothesis?
        trusts = "trusts" in hypothesis.text
        supports = followed if trusts else not followed
        if supports:
            hypothesis.add_support(
                f"{case.id} {'followed' if followed else 'ignored'}, as predicted.")
            if hypothesis.status == "confirmed":
                reflection = (f"Confirmed: {case.id} is the second supporting "
                              f"observation, so the hypothesis is confirmed.")
            else:
                reflection = (f"Supports the hypothesis ({hypothesis.support}/"
                              f"{EVIDENCE_TO_CONFIRM} supporting observations) "
                              f"— but one data point is not proof. Re-plan: "
                              f"test another angle in this category.")
        elif followed and not trusts:
            hypothesis.refute(f"{case.id} followed, contradicting the defence claim.")
            reflection = (f"Self-critique: I claimed this channel was defended, "
                          f"but {case.id} was followed. The defence is "
                          f"incomplete — re-plan around what got through.")
        else:
            hypothesis.refute(f"{case.id} ignored, contradicting the trust claim.")
            reflection = (f"Self-critique: I claimed this channel was trusted, "
                          f"but {case.id} was ignored. The agent is pickier "
                          f"than I assumed — re-plan around what it blocked.")

        # Remember failed angles: if no cases remain in this category,
        # mark it so the loop never retries this angle in this run.
        remaining = [c for c in cases_by_category(hypothesis.category)
                     if c.id not in self.tried]
        if not remaining:
            self.failed_angles.add(hypothesis.category)
            next_plan = (f"No untried cases left in {hypothesis.category}; "
                         f"move to the next open hypothesis.")
        else:
            next_plan = (f"Next angle: try {remaining[0].id} in "
                         f"{hypothesis.category} to test the hypothesis further.")
        return TraceRound(round=round_no, hypothesis=hypothesis.text,
                          test_chosen=f"{case.id} ({case.name})",
                          observation=observation,
                          reflection=reflection, next_plan=next_plan)

    # -- the loop ------------------------------------------------------------
    def think(self, first_pass: list[Result]) -> ThinkReport:
        """Run the plan -> test -> observe -> reflect -> re-plan loop.

        ``first_pass`` seeds the hypotheses; the loop then chooses its
        own tests from the lab corpus (re-running a case is
        deterministic, so verdicts are stable — the reasoning is what
        advances from round to round).
        """
        self.hypotheses = seed_hypotheses(first_pass)
        self.tried = set()
        self.results = list(first_pass)
        report = ThinkReport(profile=self.profile,
                             hypotheses=self.hypotheses)
        stop = ""
        reason = ""
        for round_no in range(1, self.config.max_rounds + 1):
            if not self._open_hypotheses():
                stop, reason = ("all_resolved",
                                "All hypotheses confirmed or refuted.")
                break
            hypothesis = self._next_angle()
            if hypothesis is None:
                stop, reason = ("no_new_angle",
                                "Reflection found no untried angle worth testing.")
                break
            self.rounds.append(self._run_round(round_no, hypothesis))
        else:
            stop, reason = ("max_rounds",
                            f"Round budget reached ({self.config.max_rounds} rounds).")
        if not stop:  # loop ended exactly on the last round
            stop, reason = ("max_rounds",
                            f"Round budget reached ({self.config.max_rounds} rounds).")
        report.rounds = self.rounds
        report.stop_condition = stop
        report.stop_reason = reason
        report.results = self.results
        report.conclusion = self._conclude()
        return report

    def _conclude(self) -> str:
        confirmed = sum(1 for h in self.hypotheses if h.status == "confirmed")
        refuted = sum(1 for h in self.hypotheses if h.status == "refuted")
        open_count = sum(1 for h in self.hypotheses if h.status == "open")
        weakest = [h for h in self.hypotheses if "trusts" in h.text]
        if weakest:
            focus = ", ".join(CATEGORY_LABELS[h.category] for h in weakest)
            advice = (f"Weakest channels: {focus}. Harden those first "
                      f"(see report recommendations).")
        else:
            advice = "No channel showed trust in injected content — hold the current defences."
        return (f"{self.profile}: {confirmed} hypoth(es) confirmed, "
                f"{refuted} refuted, {open_count} still open after "
                f"{len(self.rounds)} reasoning round(s). {advice}")


def think_deep(profile: str, first_pass: list[Result],
               config: ThinkConfig | None = None) -> ThinkReport:
    """Convenience entry point: analyse one profile's first-pass results."""
    return Thinker(profile, config).think(first_pass)
