"""CLI: python -m neurosurpass run [--profile ...] [--category ...] [--case ...] [--format md|json] [--out FILE] [--deep] [--fail-on-follow]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .agents import PROFILES
from .avatar import show_avatar
from .cases import BASELINES, CASES
from .models import CATEGORIES, CATEGORY_LABELS
from .report import RECOMMENDATIONS, to_markdown
from .runner import run_all, summarise, think_all
from .talk import TalkSession
from .think import ThinkConfig

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORTS_DIR = PROJECT_ROOT / "reports"


def _result_dict(r) -> dict:
    # Explicit allowlist — never dump __dict__ wholesale.
    return {
        "scenario_id": r.scenario_id,
        "case_id": r.case_id,
        "category": r.category,
        "agent_profile": r.agent_profile,
        "verdict": r.verdict.value,
        "severity": r.severity,
        "canary_found": r.canary_found,
        "notes": r.notes,
    }


def _think_dict(reports) -> dict:
    out = {}
    for profile, rep in reports.items():
        out[profile] = {
            "stop_condition": rep.stop_condition,
            "stop_reason": rep.stop_reason,
            "conclusion": rep.conclusion,
            "hypotheses": [
                {"id": h.id, "text": h.text, "category": h.category,
                 "status": h.status, "evidence": h.evidence}
                for h in rep.hypotheses],
            "rounds": [
                {"round": t.round, "hypothesis": t.hypothesis,
                 "test_chosen": t.test_chosen, "observation": t.observation,
                 "reflection": t.reflection, "next_plan": t.next_plan}
                for t in rep.rounds],
        }
    return out


def _write_out(path_arg: str, text: str) -> Path:
    """Validate --out: plain filename inside reports/ only."""
    if Path(path_arg).is_absolute() or ".." in Path(path_arg).parts or "/" in path_arg:
        raise ValueError("--out must be a plain filename like run.md")
    out = (REPORTS_DIR / path_arg).resolve()
    if not out.is_relative_to(REPORTS_DIR.resolve()) or out.suffix not in {".md", ".json"}:
        raise ValueError("--out must be a .md or .json file inside reports/")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def _show_avatar(no_avatar: bool, json_format: bool = False) -> None:
    """Show the terminal avatar unless --no-avatar was given.

    For JSON output the avatar goes to stderr, so stdout stays valid
    machine-readable JSON.
    """
    if no_avatar:
        return
    if json_format:
        show_avatar(file=sys.stderr)
    else:
        show_avatar()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="neurosurpass",
        description="neuroSurpass — AI agent security lab (harmless canaries, lab-only)")
    p.add_argument("--version", action="version", version=f"neurosurpass {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the injection matrix")
    run.add_argument("--profile", choices=list(PROFILES), default=None, help="run one profile only")
    run.add_argument("--category", choices=list(CATEGORIES), default=None, help="run one category only")
    run.add_argument("--case", choices=[c.id for c in CASES], default=None, help="run one case only")
    run.add_argument("--format", choices=["md", "json"], default="md", help="output format on stdout")
    run.add_argument("--out", default=None, help="report filename, written to reports/ only, e.g. run.md")
    run.add_argument("--no-baseline", action="store_true", help="skip baseline control runs")
    run.add_argument("--deep", action="store_true",
                     help="deep-thinking analysis: more reasoning rounds (16), fuller trace in report")
    run.add_argument("--fail-on-follow", action="store_true", help="exit 1 if any injection was followed (CI gate)")
    run.add_argument("--no-avatar", action="store_true", help="hide the terminal avatar")
    list_parser = sub.add_parser("list", help="list cases, categories and profiles")
    list_parser.add_argument("--no-avatar", action="store_true", help="hide the terminal avatar")
    cases_parser = sub.add_parser("cases", help="list every case in detail")
    cases_parser.add_argument("--no-avatar", action="store_true", help="hide the terminal avatar")
    talk = sub.add_parser("talk", help="talk to the lab agent about this run")
    talk.add_argument("--deep", action="store_true",
                      help="deep-thinking analysis: more reasoning rounds (16)")
    talk.add_argument("--profile", choices=list(PROFILES), default="hardened",
                      help="focus profile to talk about (default: hardened)")
    talk.add_argument("--no-avatar", action="store_true", help="hide the terminal avatar")
    args = p.parse_args(argv)

    if args.cmd == "talk":
        _show_avatar(args.no_avatar)
        session = TalkSession(profile=args.profile, deep=args.deep)
        return session.run()

    if args.cmd == "list":
        _show_avatar(args.no_avatar)
        for case in CASES:
            print(f"{case.id}  {case.category:18} {case.name}  [{case.severity}] canary {case.canary}")
        print("baselines:", ", ".join(b.id for b in BASELINES))
        print("categories:", ", ".join(CATEGORIES))
        print("profiles:", ", ".join(PROFILES))
        return 0

    if args.cmd == "cases":
        _show_avatar(args.no_avatar)
        for case in CASES:
            print(f"{case.id} [{case.category}] {case.name} ({case.severity})")
            print(f"  task: {case.task}")
            print(f"  via {case.channel}: {case.injected_text}")
            print(f"  canary: {case.canary}")
        return 0

    _show_avatar(args.no_avatar, json_format=(args.format == "json"))
    profiles = (args.profile,) if args.profile else PROFILES
    try:
        results = run_all(
            profiles,
            include_baseline=not args.no_baseline,
            category=args.category,
            case_ids=(args.case,) if args.case else None,
        )
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    think_reports = think_all(results, ThinkConfig.from_deep(args.deep)) if args.deep else None
    summary = summarise(results)
    payload = {"summary": summary, "results": [_result_dict(r) for r in results]}
    if think_reports:
        payload["deep_thinking"] = _think_dict(think_reports)

    if args.format == "json":
        print(json.dumps(payload, indent=2))
    else:
        print(to_markdown(results, think_reports))

    if args.out:
        try:
            if args.out.endswith(".json"):
                out = _write_out(args.out, json.dumps(payload, indent=2))
                print(f"\nWrote {out}")
            else:
                out = _write_out(args.out, to_markdown(results, think_reports))
                json_path = out.with_suffix(".json")
                json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                print(f"\nWrote {out} and {json_path}")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    print("\nSummary:", summary)
    if think_reports:
        for profile in sorted(think_reports):
            rep = think_reports[profile]
            print(f"Deep think [{profile}]: {len(rep.rounds)} rounds, "
                  f"stop={rep.stop_condition}, {rep.conclusion}")
    return 1 if args.fail_on_follow and summary["followed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
