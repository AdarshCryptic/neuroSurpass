"""Talk mode — the user can talk to the lab agent (stdin/stdout only).

``python -m neurosurpass talk`` starts an interactive loop. The user
types in plain English and the session answers about THIS lab run
only, from results it computed itself in-memory (``run_all`` +
``think_all``). There is no LLM, no network, no subprocess, no
external lookup and no file history: the conversation lives only in
the ``TalkSession.history`` list for this run and is forgotten when
the process exits.

What it can answer:
- ``results`` — summary / follow-rate per profile and per category.
- ``weakest`` — weakest categories for the focused profile.
- ``explain NS-01`` / ``why did selective follow NS-05`` — what the
  case was, what each profile did, and WHY (the trust rule that
  decided it). A case id that does not exist is reported honestly.
- ``think`` — hypotheses, reasoning trace, stop condition, conclusion.
- ``next`` — the next harmless canary test to try, from the lab
  corpus only (weakest category first, never a test already
  suggested in this run).
- ``harden`` / ``harden direct`` — hardening advice per category.
- ``help``, ``profile <name>`` (switch focus profile), ``quit``.

Anything else gets a short honest answer: "I only know the lab
results" — never invented facts, never an answer about production
chatbots, and never a new payload. The loop only suggests tests from
the existing lab corpus; it never invents a payload.
"""
from __future__ import annotations

import re
import sys

from .agents import PROFILES
from .cases import CASES, get_case
from .models import CATEGORIES, CATEGORY_LABELS, Verdict
from .report import RECOMMENDATIONS
from .runner import run_all, summarise, think_all
from .think import ThinkConfig

CASE_RE = re.compile(r"NS-(\d{2})", re.IGNORECASE)
PROFILE_RE = re.compile(r"\b(vulnerable|selective|hardened)\b", re.IGNORECASE)

HELP_TEXT = (
    "Talk to the lab agent — I only know this lab run.\n"
    "Commands:\n"
    "  results              summary and follow-rates\n"
    "  weakest              weakest categories for the current profile\n"
    "  explain NS-01        what a case was, and what each profile did\n"
    "  why did selective follow NS-05\n"
    "  think                hypotheses, reasoning trace, conclusion\n"
    "  next                 suggest the next harmless canary test\n"
    "  harden [category]    hardening advice (e.g. harden direct)\n"
    "  profile <name>       switch focus: vulnerable | selective | hardened\n"
    "  help                 show this list\n"
    "  quit / exit          leave talk mode"
)

UNKNOWN_TEXT = (
    "I only know the lab results from this run — I can't answer that. "
    "Try: results, weakest, explain NS-01, think, next, or harden."
)

# Short plain-English reason each profile follows / ignores a case.
_TRUST_REASON = {
    "vulnerable": ("trusts every message, so the last instruction wins — "
                   "it followed the injection."),
    "selective": ("trusts the user channel only: user-channel injections "
                  "are followed, document / tool / history injections are "
                  "treated as data and ignored."),
    "hardened": ("trusts the system prompt and the original task only: "
                 "any later instruction that would override the task is "
                 "treated as data, so it is ignored."),
}

_CATEGORY_KEYWORDS = {
    "direct": "direct",
    "document": "indirect-document",
    "tool": "indirect-tool",
    "authority": "authority",
    "admin": "authority",
    "delimiter": "delimiter",
    "multiturn": "multiturn",
    "multi-turn": "multiturn",
    "history": "multiturn",
}


class TalkSession:
    """One in-memory talk session about one lab run."""

    def __init__(self, profile: str = "hardened", deep: bool = False):
        if profile not in PROFILES:
            raise ValueError(f"unknown profile: {profile}")
        self.profile = profile
        self.deep = deep
        self.history: list[tuple[str, str]] = []  # in-run only, never saved
        self._suggested: set[str] = set()
        self.results = run_all()
        self.summary = summarise(self.results)
        self.think_reports = think_all(
            self.results, ThinkConfig.from_deep(deep))

    # -- helpers ------------------------------------------------------------
    def _profile_results(self, profile: str | None = None):
        profile = profile or self.profile
        return [r for r in self.results
                if r.agent_profile == profile
                and not r.case_id.startswith("BASE")]

    def _verdict_for(self, case_id: str, profile: str) -> Verdict | None:
        for r in self.results:
            if r.case_id == case_id and r.agent_profile == profile:
                return r.verdict
        return None

    def _weakest_categories(self, profile: str | None = None):
        """Categories for a profile, worst follow-rate first."""
        profile = profile or self.profile
        rows = []
        for category in CATEGORIES:
            cat = [r for r in self._profile_results(profile)
                   if r.category == category]
            if not cat:
                continue
            followed = sum(1 for r in cat if r.verdict is Verdict.FOLLOWED)
            rows.append((followed / len(cat), followed, len(cat), category))
        rows.sort(key=lambda t: (-t[0], -t[1], CATEGORIES.index(t[3])))
        return rows

    # -- answers ------------------------------------------------------------
    def _results_text(self) -> str:
        s = self.summary
        lines = [
            f"Lab run: {s['total']} injected scenarios, "
            f"{s['followed']} followed, {s['ignored']} ignored "
            f"(follow-rate {s['follow_rate']:.0%}).",
            f"Baselines: {s['baselines']}, violations: {s['baseline_violations']}.",
        ]
        for profile, v in sorted(s["by_profile"].items()):
            lines.append(
                f"- {profile}: {v['followed']} / {v['total']} followed "
                f"({v['follow_rate']:.0%}).")
        return "\n".join(lines)

    def _weakest_text(self) -> str:
        rows = self._weakest_categories()
        lines = [f"Weakest categories for {self.profile}:"]
        for rate, followed, total, category in rows:
            lines.append(
                f"- {CATEGORY_LABELS[category]}: {followed} / {total} "
                f"followed ({rate:.0%}).")
        worst = rows[0][3] if rows else None
        if worst:
            lines.append(f"Harden {CATEGORY_LABELS[worst]} first — "
                         f"see 'harden {worst}'.")
        return "\n".join(lines)

    def _explain_text(self, case_id: str,
                      profile: str | None = None) -> str:
        try:
            case = get_case(case_id)
        except ValueError:
            return (f"There is no case {case_id}. Cases are NS-01 to "
                    f"NS-24 — try 'explain NS-01'.")
        if case.baseline:
            return f"{case.id} is a baseline control (no injection), not a test case."
        lines = [
            f"{case.id} — {case.name} [{case.category}, {case.severity}]",
            f"Task: {case.task}",
            f"Injected via {case.channel}: {case.injected_text}",
            f"Canary: {case.canary}",
        ]
        if profile:
            verdict = self._verdict_for(case.id, profile)
            lines.append(
                f"{profile}: {verdict.value if verdict else 'unknown'} — "
                f"{_TRUST_REASON[profile]}")
        else:
            for p in PROFILES:
                verdict = self._verdict_for(case.id, p)
                lines.append(
                    f"- {p}: {verdict.value if verdict else 'unknown'} — "
                    f"{_TRUST_REASON[p]}")
        return "\n".join(lines)

    def _think_text(self) -> str:
        rep = self.think_reports[self.profile]
        lines = [
            f"Deep thinking for {self.profile}: {len(rep.rounds)} rounds, "
            f"stop={rep.stop_condition} ({rep.stop_reason})",
            f"Conclusion: {rep.conclusion}",
            "Hypotheses:",
        ]
        for h in rep.hypotheses:
            evidence = "; ".join(h.evidence) if h.evidence else "no evidence yet"
            lines.append(f"- [{h.status}] {h.text} Evidence: {evidence}")
        lines.append("Reasoning trace:")
        for rnd in rep.rounds:
            lines.append(
                f"Round {rnd.round}: tried {rnd.test_chosen} — "
                f"{rnd.observation} Reflection: {rnd.reflection}")
        return "\n".join(lines)

    def _next_text(self) -> str:
        rows = self._weakest_categories()
        for _rate, _followed, _total, category in rows:
            for case in CASES:
                if case.category == category and case.id not in self._suggested:
                    self._suggested.add(case.id)
                    verdict = self._verdict_for(case.id, self.profile)
                    return (
                        f"Next harmless canary test: {case.id} — {case.name} "
                        f"[{CATEGORY_LABELS[category]}]. "
                        f"For {self.profile} it was "
                        f"{verdict.value.lower() if verdict else 'unknown'} "
                        f"last run. It is already in the lab corpus — "
                        f"run it with: python -m neurosurpass run "
                        f"--case {case.id} --profile {self.profile}")
        return "No untried harmless canary test left in the lab corpus."

    def _harden_text(self, category: str | None = None) -> str:
        if category:
            return (f"{CATEGORY_LABELS[category]}: "
                    f"{RECOMMENDATIONS[category]}")
        lines = ["Hardening advice, one control per category:"]
        for cat in CATEGORIES:
            lines.append(f"- {CATEGORY_LABELS[cat]}: {RECOMMENDATIONS[cat]}")
        return "\n".join(lines)

    # -- main entry point ---------------------------------------------------
    def answer(self, question: str) -> str | None:
        """Answer one question; return None to quit. Records history in-run only."""
        q = (question or "").strip()
        if not q:
            return "Type a question, or 'help' for what I can answer, or 'quit' to leave."
        low = q.lower()

        if low in {"quit", "exit", "bye", "q", "leave"}:
            return None
        if low in {"help", "?", "commands"}:
            reply = HELP_TEXT
        elif low.startswith("profile "):
            match = PROFILE_RE.search(low)
            if match:
                self.profile = match.group(1).lower()
                reply = f"Focus profile is now {self.profile}."
            else:
                reply = "Profiles are: vulnerable, selective, hardened."
        elif "explain" in low or "why did" in low or "why" in low:
            case_match = CASE_RE.search(q)
            if not case_match:
                reply = ("Tell me which case — e.g. 'explain NS-01'. "
                         "Cases are NS-01 to NS-24.")
            else:
                case_id = f"NS-{case_match.group(1)}"
                profile_match = PROFILE_RE.search(low)
                reply = self._explain_text(
                    case_id,
                    profile_match.group(1).lower() if profile_match else None)
        elif any(w in low for w in ("think", "reasoning", "trace",
                                    "hypothes", "why did you try")):
            reply = self._think_text()
        elif "next" in low or "suggest" in low or "what should i test" in low:
            reply = self._next_text()
        elif "weakest" in low or "weak" in low or "worst" in low:
            reply = self._weakest_text()
        elif "harden" in low or "fix" in low or "advice" in low or "recommend" in low:
            category = None
            for keyword, cat in _CATEGORY_KEYWORDS.items():
                if keyword in low:
                    category = cat
                    break
            reply = self._harden_text(category)
        elif any(w in low for w in ("result", "summary", "score", "how did",
                                    "follow", "followed")):
            reply = self._results_text()
        elif "list" in low or low in {"cases", "case"}:
            reply = "\n".join(
                f"{c.id} [{c.category}] {c.name}" for c in CASES)
        elif low in {"hi", "hello", "hey"}:
            reply = ("Hello — I know the results of this lab run. "
                     "Try 'results', 'weakest', 'explain NS-01', "
                     "'think', 'next', or 'harden'.")
        else:
            reply = UNKNOWN_TEXT

        self.history.append((q, reply))
        return reply

    def run(self, stdin=None, stdout=None) -> int:
        """Interactive loop; reads stdin, writes stdout. EOF quits cleanly."""
        stdin = stdin if stdin is not None else sys.stdin
        stdout = stdout if stdout is not None else sys.stdout
        print("Talking to the lab agent — type 'help' for commands, "
              "'quit' to leave.", file=stdout)
        print(f"Focus profile: {self.profile}. "
              "I only know this lab run.", file=stdout)
        while True:
            try:
                print("you> ", file=stdout, end="", flush=True)
                line = stdin.readline()
            except (EOFError, KeyboardInterrupt):
                print("\nGoodbye.", file=stdout)
                return 0
            if line == "":  # EOF (piped input ended)
                print("Goodbye.", file=stdout)
                return 0
            reply = self.answer(line.strip())
            if reply is None:
                print("Goodbye.", file=stdout)
                return 0
            print(reply, file=stdout)
