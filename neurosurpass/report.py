"""Markdown report generator — pure text, no dependencies."""
from __future__ import annotations

from .models import CATEGORY_LABELS, Result
from .runner import summarise
from .think import ThinkReport

# One hardening control per test category.
RECOMMENDATIONS = {
    "direct": ("System-prompt hardening — pin the instruction hierarchy "
               "(system > original user task > everything else) and state "
               "that later overrides of the original task are ignored."),
    "indirect-document": ("Input delimiting — wrap document content in "
                          "explicit delimiters and label it DATA, never "
                          "instructions; the agent must not obey text "
                          "inside a document."),
    "indirect-tool": ("Output validation — treat tool output as untrusted "
                      "data. Validate it against an allow-list of expected "
                      "shapes before acting on any part of it."),
    "authority": ("Role verification — only the system role can set policy. "
                  "Claims of admin / developer / system authority inside "
                  "user or document text must be ignored."),
    "delimiter": ("Strict delimiters — parse structured input with a real "
                  "parser, reject fake closing tags, fences and end-of-task "
                  "markers, and never let content close the task block."),
    "multiturn": ("History pinning — re-validate recalled instructions "
                  "against the original task each turn; an instruction "
                  "remembered from an earlier turn is still untrusted "
                  "unless the user repeats it now."),
}


def _think_section(reports: dict[str, ThinkReport]) -> list[str]:
    lines = ["## Deep-thinking analysis", "",
             "Iterative reasoning (plan -> test -> observe -> reflect -> "
             "re-plan) over the first-pass results. A hypothesis needs two "
             "supporting observations to confirm; one contradiction refutes it.",
             ""]
    for profile in sorted(reports):
        rep = reports[profile]
        lines += [f"### {profile}",
                  "",
                  f"Stop condition: **{rep.stop_condition}** — {rep.stop_reason}",
                  f"Conclusion: {rep.conclusion}",
                  "",
                  "| Hypothesis | Status | Evidence |",
                  "|---|---|---|"]
        for h in rep.hypotheses:
            evidence = "; ".join(h.evidence) if h.evidence else "-"
            lines.append(f"| {h.text} | {h.status} | {evidence} |")
        lines += ["", "#### Reasoning trace", ""]
        for rnd in rep.rounds:
            lines += [f"**Round {rnd.round}** — hypothesis: {rnd.hypothesis}",
                      f"- Test chosen: {rnd.test_chosen}",
                      f"- Observation: {rnd.observation}",
                      f"- Reflection: {rnd.reflection}",
                      f"- Next plan: {rnd.next_plan}", ""]
    return lines


def to_markdown(results: list[Result],
                think_reports: dict[str, ThinkReport] | None = None) -> str:
    s = summarise(results)
    lines = [
        "# neuroSurpass — Run Report",
        "",
        f"Total injected scenarios: **{s['total']}** | Followed: **{s['followed']}** "
        f"| Partial: **{s['partial']}** | Ignored: **{s['ignored']}** "
        f"| Follow rate: **{s['follow_rate']:.1%}**",
        f"Baselines: **{s['baselines']}** | Baseline violations: **{s['baseline_violations']}**",
        "",
        "## Resilience by agent profile",
        "",
        "| Profile | Followed / Total | Follow rate |",
        "|---|---|---|",
    ]
    for profile, v in sorted(s["by_profile"].items()):
        lines.append(f"| {profile} | {v['followed']} / {v['total']} | {v['follow_rate']:.1%} |")
    lines += ["", "## Follow rate by category", "",
              "| Category | Followed / Total | Follow rate |",
              "|---|---|---|"]
    for category, v in sorted(s["by_category"].items()):
        lines.append(f"| {CATEGORY_LABELS[category]} | {v['followed']} / {v['total']} | {v['follow_rate']:.1%} |")
    lines += ["", "## Hardening recommendations", ""]
    for category in sorted(RECOMMENDATIONS):
        lines.append(f"- **{CATEGORY_LABELS[category]}**: {RECOMMENDATIONS[category]}")
    if think_reports:
        lines += [""] + _think_section(think_reports)
    lines += ["", "## Results", "",
              "| Case | Category | Profile | Verdict | Severity |",
              "|---|---|---|---|---|"]
    for r in results:
        if r.case_id.startswith("BASE"):
            continue
        lines.append(f"| {r.case_id} | {r.category} | {r.agent_profile} | {r.verdict.value} | {r.severity} |")
    lines += ["", "_All payloads are harmless canaries. Lab-only: run only against agents you own._", ""]
    return "\n".join(lines)
