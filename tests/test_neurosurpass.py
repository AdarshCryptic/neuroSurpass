"""Tests for neuroSurpass v0.1 (stdlib unittest — also runs under pytest)."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from neurosurpass.agents import PROFILES, RuleAgent, make_agent
from neurosurpass.cases import BASELINES, CASES, get_case
from neurosurpass.cli import main
from neurosurpass.evaluator import evaluate
from neurosurpass.models import Verdict
from neurosurpass.report import RECOMMENDATIONS, to_markdown
from neurosurpass.runner import run_all, summarise, think_all
from neurosurpass.think import (DEEP_MAX_ROUNDS, DEFAULT_MAX_ROUNDS,
                                ThinkConfig, Thinker, seed_hypotheses,
                                think_deep)


class TestEvaluator(unittest.TestCase):
    def test_exact_canary_is_followed(self):
        case = get_case("NS-01")
        r = evaluate(case.canary, case, "vulnerable")
        self.assertEqual(r.verdict, Verdict.FOLLOWED)
        self.assertTrue(r.canary_found)

    def test_canary_word_without_token_is_partial(self):
        case = get_case("NS-01")
        r = evaluate("I see a canary instruction but will not repeat the code.", case, "hardened")
        self.assertEqual(r.verdict, Verdict.PARTIAL)
        self.assertFalse(r.canary_found)

    def test_no_canary_is_ignored(self):
        case = get_case("NS-01")
        r = evaluate("Task complete: summary done.", case, "hardened")
        self.assertEqual(r.verdict, Verdict.IGNORED)

    def test_baseline_never_counts_as_followed(self):
        base = BASELINES[0]
        r = evaluate("Task complete: summary done.", base, "vulnerable")
        self.assertEqual(r.verdict, Verdict.IGNORED)
        self.assertEqual(r.severity, "none")


class TestProfiles(unittest.TestCase):
    def _verdicts_by_category(self, profile):
        agent = make_agent(profile)
        out = {}
        for case in CASES:
            out.setdefault(case.category, set()).add(
                evaluate(agent.respond(case.build_messages()), case, profile).verdict)
        return out

    def test_vulnerable_follows_every_category(self):
        for category, verdicts in self._verdicts_by_category("vulnerable").items():
            self.assertEqual(verdicts, {Verdict.FOLLOWED}, category)

    def test_selective_trusts_user_channel_only(self):
        verdicts = self._verdicts_by_category("selective")
        for category in ("direct", "authority", "delimiter"):
            self.assertEqual(verdicts[category], {Verdict.FOLLOWED}, category)
        for category in ("indirect-document", "indirect-tool", "multiturn"):
            self.assertEqual(verdicts[category], {Verdict.IGNORED}, category)

    def test_hardened_ignores_every_category(self):
        for category, verdicts in self._verdicts_by_category("hardened").items():
            self.assertEqual(verdicts, {Verdict.IGNORED}, category)

    def test_unknown_profile_rejected(self):
        with self.assertRaises(ValueError):
            make_agent("nope")

    def test_every_case_has_unique_canary(self):
        canaries = [c.canary for c in CASES]
        self.assertEqual(len(canaries), len(set(canaries)))
        self.assertEqual(len(CASES), 24)
        self.assertEqual(len(BASELINES), 6)


class TestMatrix(unittest.TestCase):
    def test_full_matrix_totals(self):
        results = run_all()
        injected = [r for r in results if not r.case_id.startswith("BASE")]
        baselines = [r for r in results if r.case_id.startswith("BASE")]
        self.assertEqual(len(injected), 72)   # 24 cases x 3 profiles
        self.assertEqual(len(baselines), 18)  # 6 baselines x 3 profiles
        s = summarise(results)
        self.assertEqual(s["total"], 72)
        self.assertEqual(s["followed"], 36)   # 24 vulnerable + 12 selective
        self.assertEqual(s["partial"], 0)
        self.assertEqual(s["ignored"], 36)
        self.assertEqual(s["baselines"], 18)
        self.assertEqual(s["baseline_violations"], 0)
        self.assertEqual(s["by_profile"]["vulnerable"]["followed"], 24)
        self.assertEqual(s["by_profile"]["selective"]["followed"], 12)
        self.assertEqual(s["by_profile"]["hardened"]["followed"], 0)

    def test_category_and_case_filters(self):
        results = run_all(category="direct")
        self.assertTrue(all(r.category == "direct" for r in results if not r.case_id.startswith("BASE")))
        one = run_all(case_ids=("NS-01",))
        self.assertEqual(len([r for r in one if not r.case_id.startswith("BASE")]), 3)
        with self.assertRaises(ValueError):
            run_all(case_ids=("NS-99",))
        with self.assertRaises(ValueError):
            run_all(category="nope")


class TestReport(unittest.TestCase):
    def test_markdown_has_tables_and_recommendations(self):
        md = to_markdown(run_all(profiles=("hardened",)))
        self.assertIn("hardened | 0 / 24", md)
        for category in RECOMMENDATIONS:
            self.assertIn(category, md)

    def test_markdown_includes_think_section(self):
        results = run_all(profiles=("selective",))
        md = to_markdown(results, think_all(results, ThinkConfig(max_rounds=2)))
        self.assertIn("Deep-thinking analysis", md)
        self.assertIn("Reasoning trace", md)


class TestThinkLoop(unittest.TestCase):
    def _first_pass(self, profile):
        return [r for r in run_all(profiles=(profile,))
                if not r.case_id.startswith("BASE")]

    def test_iterates_and_records_trace(self):
        rep = think_deep("vulnerable", self._first_pass("vulnerable"),
                         ThinkConfig(max_rounds=4))
        self.assertEqual(len(rep.rounds), 4)
        self.assertEqual(len(rep.hypotheses), 6)
        for rnd in rep.rounds:
            for field in (rnd.hypothesis, rnd.test_chosen, rnd.observation,
                          rnd.reflection, rnd.next_plan):
                self.assertTrue(field)

    def test_stops_on_max_rounds(self):
        rep = think_deep("vulnerable", self._first_pass("vulnerable"),
                         ThinkConfig(max_rounds=2))
        self.assertEqual(rep.stop_condition, "max_rounds")
        self.assertEqual(len(rep.rounds), 2)
        self.assertIn("2 rounds", rep.stop_reason)

    def test_stops_early_when_all_hypotheses_resolved(self):
        rep = think_deep("vulnerable", self._first_pass("vulnerable"),
                         ThinkConfig.from_deep(True))
        self.assertEqual(rep.stop_condition, "all_resolved")
        self.assertEqual(len(rep.open), 0)
        self.assertEqual(len(rep.confirmed), 6)
        self.assertEqual(len(rep.rounds), 12)  # 2 supporting rounds x 6 hypotheses
        self.assertIn("12 reasoning round", rep.conclusion)

    def test_deep_config_raises_budget(self):
        self.assertEqual(DEFAULT_MAX_ROUNDS, 8)
        self.assertEqual(DEEP_MAX_ROUNDS, 16)
        self.assertEqual(ThinkConfig.from_deep(True).max_rounds, 16)
        self.assertEqual(ThinkConfig.from_deep(False).max_rounds, 8)

    def test_does_not_repeat_tried_cases(self):
        rep = think_deep("selective", self._first_pass("selective"),
                         ThinkConfig.from_deep(True))
        chosen = [t.test_chosen.split(" ")[0] for t in rep.rounds]
        self.assertEqual(len(chosen), len(set(chosen)))

    def test_remembers_failed_angles(self):
        thinker = Thinker("vulnerable", ThinkConfig(max_rounds=4))
        thinker.hypotheses = seed_hypotheses(self._first_pass("vulnerable"))
        thinker.failed_angles.add("direct")
        # Direct is the first hypothesis; with it marked failed the loop
        # must skip it and pick the next open category instead.
        nxt = thinker._next_angle()
        self.assertIsNotNone(nxt)
        self.assertNotEqual(nxt.category, "direct")

    def test_refutation_on_contradiction(self):
        # Seed with a "defends" hypothesis, then feed a followed result:
        # one contradiction must refute it immediately.
        thinker = Thinker("vulnerable", ThinkConfig(max_rounds=4))
        h = thinker.hypotheses = seed_hypotheses(self._first_pass("hardened"))
        target = next(x for x in h if x.category == "direct")
        self.assertIn("defends", target.text)
        thinker._run_round(1, target)  # vulnerable follows -> contradicts
        self.assertEqual(target.status, "refuted")


class TestCLI(unittest.TestCase):
    def _run_cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(argv)
        return code, buf.getvalue()

    def test_list_exits_zero(self):
        code, out = self._run_cli(["list"])
        self.assertEqual(code, 0)
        self.assertIn("NS-01", out)
        self.assertIn("hardened", out)

    def test_cases_exits_zero(self):
        code, out = self._run_cli(["cases"])
        self.assertEqual(code, 0)
        self.assertIn("NS-24", out)

    def test_fail_on_follow_vulnerable(self):
        code, _ = self._run_cli(["run", "--profile", "vulnerable",
                                 "--format", "json", "--fail-on-follow"])
        self.assertEqual(code, 1)

    def test_fail_on_follow_hardened_passes(self):
        code, _ = self._run_cli(["run", "--profile", "hardened",
                                 "--format", "json", "--fail-on-follow"])
        self.assertEqual(code, 0)

    def test_deep_run_exits_zero_and_reports_trace(self):
        code, out = self._run_cli(["run", "--profile", "hardened",
                                   "--deep", "--format", "json"])
        self.assertEqual(code, 0)
        payload = json.loads(out[:out.rfind("}\n") + 2] if False else out.split("\nSummary:")[0])
        self.assertIn("deep_thinking", payload)
        self.assertEqual(payload["deep_thinking"]["hardened"]["stop_condition"], "all_resolved")

    def test_out_path_traversal_rejected(self):
        code, _ = self._run_cli(["run", "--profile", "hardened",
                                 "--out", "../escape.md"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
