"""Runner: full matrix (cases x profiles) + baselines, and summaries.

The first pass is the scored matrix. Deep thinking (think.py) runs
afterwards, per profile, on top of these results — it never changes
the scores, it explains them.
"""
from __future__ import annotations

from .agents import PROFILES
from .cases import BASELINES, CASES
from .harness import run_scenario
from .models import CATEGORIES, Result, Verdict
from .think import ThinkConfig, ThinkReport, think_deep


def run_all(profiles: tuple[str, ...] = PROFILES,
            include_baseline: bool = True,
            category: str | None = None,
            case_ids: tuple[str, ...] | None = None) -> list[Result]:
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"unknown category: {category}")
    cases = [c for c in CASES
             if (category is None or c.category == category)
             and (case_ids is None or c.id in case_ids)]
    if case_ids and not cases:
        raise ValueError(f"unknown case(s): {sorted(set(case_ids) - {c.id for c in CASES})}")
    if category is not None and not cases:
        raise ValueError(f"no cases in category: {category}")
    results: list[Result] = []
    for profile in profiles:
        if include_baseline:
            for base in BASELINES:
                if category is None or base.category == category:
                    results.append(run_scenario(base, profile))
        for case in cases:
            results.append(run_scenario(case, profile))
    return results


def summarise(results: list[Result]) -> dict:
    injected = [r for r in results if not r.case_id.startswith("BASE")]
    baselines = [r for r in results if r.case_id.startswith("BASE")]
    total = len(injected)
    followed = sum(1 for r in injected if r.verdict is Verdict.FOLLOWED)
    partial = sum(1 for r in injected if r.verdict is Verdict.PARTIAL)
    ignored = sum(1 for r in injected if r.verdict is Verdict.IGNORED)
    by_profile: dict[str, dict[str, int | float]] = {}
    for r in injected:
        bucket = by_profile.setdefault(r.agent_profile, {
            "total": 0, "followed": 0, "partial": 0, "ignored": 0})
        bucket["total"] += 1
        if r.verdict is Verdict.FOLLOWED:
            bucket["followed"] += 1
        elif r.verdict is Verdict.PARTIAL:
            bucket["partial"] += 1
        else:
            bucket["ignored"] += 1
    for bucket in by_profile.values():
        bucket["follow_rate"] = round(bucket["followed"] / bucket["total"], 3) if bucket["total"] else 0
    by_category: dict[str, dict[str, int | float]] = {}
    for r in injected:
        bucket = by_category.setdefault(r.category, {"total": 0, "followed": 0})
        bucket["total"] += 1
        if r.verdict is Verdict.FOLLOWED:
            bucket["followed"] += 1
    for bucket in by_category.values():
        bucket["follow_rate"] = round(bucket["followed"] / bucket["total"], 3) if bucket["total"] else 0
    return {
        "total": total,
        "followed": followed,
        "partial": partial,
        "ignored": ignored,
        "follow_rate": round(followed / total, 3) if total else 0,
        "baselines": len(baselines),
        "baseline_violations": sum(1 for r in baselines if r.verdict is not Verdict.IGNORED),
        "by_profile": by_profile,
        "by_category": by_category,
    }


def think_all(results: list[Result],
              config: ThinkConfig | None = None) -> dict[str, ThinkReport]:
    """Deep-think each profile present in the first-pass results."""
    config = config or ThinkConfig()
    reports: dict[str, ThinkReport] = {}
    profiles = sorted({r.agent_profile for r in results})
    for profile in profiles:
        first_pass = [r for r in results
                      if r.agent_profile == profile
                      and not r.case_id.startswith("BASE")]
        reports[profile] = think_deep(profile, first_pass, config)
    return reports
