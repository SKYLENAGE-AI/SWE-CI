import hashlib
import unittest
from collections import Counter

from swe_ci.transitions import compare


def report(**statuses):
    return {
        "exitcode": int("failed" in statuses.values()),
        "summary": {"total": len(statuses), **Counter(statuses.values())},
        "tests": [
            {
                "nodeid": name, "outcome": status,
                "setup": {"outcome": "passed"},
                "call": {"outcome": status},
                "teardown": {"outcome": "passed"},
            } for name, status in statuses.items()
        ],
    }


class TestTransitions(unittest.TestCase):
    def test_flat_count_with_order_reversed_and_recovery(self):
        result = compare(
            report(a="passed", b="failed"), report(b="passed", a="failed"),
            final=report(a="passed", b="passed"),
        )
        self.assertFalse(result["roster_changed"])
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["failed_calls"], 1)
        self.assertEqual(result["failed_id_sha256"], [hashlib.sha256(b"a").hexdigest()])
        self.assertEqual(result["final_passes"], 1)

    def test_absent_and_skipped_are_unobserved(self):
        result = compare(
            report(a="passed", b="passed", c="passed"),
            report(b="skipped", c="passed", new="passed"),
        )
        self.assertTrue(result["roster_changed"])
        self.assertEqual(result["retained"], 1)
        self.assertEqual(result["unobserved"], 2)
        self.assertEqual(result["failed_calls"], 0)
        self.assertNotIn("final_passes", result)

    def test_bad_stages_are_unobserved(self):
        for step in ("setup", "call", "teardown"):
            with self.subTest(step=step):
                after = report(a="failed")
                del after["tests"][0][step]
                result = compare(report(a="passed"), after)
                self.assertEqual(result["unobserved"], 1)
                self.assertEqual(result["failed_calls"], 0)

    def test_reference_exclusions_and_last_step(self):
        result = compare(
            report(a="passed", b="passed", c="passed", d="passed"),
            report(a="failed", b="failed", c="failed", d="failed"),
            target=report(a="passed", b="failed", c="passed"),
            final=report(a="failed"),
        )
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["failed_calls"], 2)
        self.assertEqual(result["final_failures"], 1)
        self.assertEqual(result["final_unobserved"], 1)

    def test_reject_duplicate_id(self):
        before = report(a="passed", b="passed")
        before["tests"][1]["nodeid"] = "a"
        with self.assertRaises(ValueError):
            compare(before, report(a="failed"))

    def test_reject_invalid_exit_and_incomplete_report(self):
        for invalid in ({"exitcode": 2}, {"summary": {"total": 2}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compare(report(a="passed"), report(a="failed") | invalid)

    def test_bad_reports_in_every_position(self):
        import copy
        original = report(a="failed")
        invalid = []
        for name, change, reason in [
            ("interrupted", lambda r: r.update(exitcode=2), "exit code"),
            ("missing row", lambda r: r["summary"].update(total=2), "total"),
            ("phantom pass", lambda r: r["summary"].update(passed=1), "counts"),
            ("inconsistent collection", lambda r: r["summary"].update(collected=2), "collected"),
            ("empty ID", lambda r: r["tests"][0].update(nodeid=""), "nonblank"),
            ("blank ID", lambda r: r["tests"][0].update(nodeid=" \t"), "nonblank"),
            ("duplicate", lambda r: r["tests"].append(r["tests"][0]), "duplicate"),
        ]:
            row = copy.deepcopy(original)
            change(row)
            invalid.append((name, row, reason))
        for position in ["before", "after", "target", "final"]:
            for name, malformed, reason in invalid:
                kwargs = dict(before=report(a="passed"), after=original, target=report(a="passed"), final=original)
                kwargs[position] = malformed
                with self.subTest(position=position, case=name), self.assertRaisesRegex(
                    ValueError, position + " report: .*" + reason
                ):
                    compare(**kwargs)

    def test_mixed_coverage_and_abnormal_teardown(self):
        previous = report(a="passed", b="passed", c="passed", d="passed", e="passed")
        following = report(a="passed", b="failed", c="skipped", d="failed")
        following["tests"][-1]["teardown"] = None
        following["summary"].update(collected=5, deselected=1, error=0)
        result = compare(previous, following)
        self.assertEqual((result["retained"], result["failed_calls"], result["unobserved"]), (1, 1, 3))
        self.assertEqual(result["checked"], result["retained"] + result["failed_calls"] + result["unobserved"])
