"""Follow pytest IDs without changing benchmark scores. Shared IDs need not have unchanged source bytes."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def validate_counts(exitcode, summary, counts):
    """Check row counts in both directions. Deselected items have no test row."""
    if type(exitcode) is not int or exitcode not in (0, 1):
        raise ValueError("expected a completed report with pytest exit code 0 or 1")
    if not isinstance(summary, dict) or "total" not in summary:
        raise ValueError("missing pytest summary or total")
    if any(type(n) is not int or n < 0 for n in summary.values()):
        raise ValueError("summary counts must be nonnegative integers")
    total = sum(counts.values())
    if not total or summary["total"] != total:
        raise ValueError("summary total does not match recorded tests")
    if "collected" in summary and summary["collected"] != total + summary.get("deselected", 0):
        raise ValueError("collected count does not match recorded and deselected tests")
    if counts.keys() & {"total", "collected", "deselected", "P", "F"}:
        raise ValueError("reserved name used as a test outcome")
    outcomes = summary.keys() - {"total", "collected", "deselected"}
    for key in outcomes | counts.keys():
        if summary.get(key, 0) != counts.get(key, 0):
            raise ValueError("outcome counts disagree with recorded tests")


def outcomes(report):
    """Index completed calls. Keep skipped tests and stage errors unclassified."""
    if not isinstance(report, dict) or not isinstance(report.get("tests"), list):
        raise ValueError("expected a pytest report with a test array")
    counts = Counter()
    result = {}
    for row in report["tests"]:
        if not isinstance(row, dict):
            raise ValueError("expected a test object")
        name, status = row.get("nodeid"), row.get("outcome")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("expected a nonblank node ID")
        if name in result:
            raise ValueError("duplicate node ID")
        if not isinstance(status, str) or not status.strip():
            raise ValueError("missing test outcome")
        counts[status] += 1
        expected = {"setup": "passed", "call": status, "teardown": "passed"}
        regular = status in ("passed", "failed") and all(
            isinstance(row.get(phase), dict) and row[phase].get("outcome") == value
            for phase, value in expected.items()
        )
        result[name] = status if regular else None
    validate_counts(report.get("exitcode"), report.get("summary"), counts)
    return result


def read_outcomes(report, role):
    try:
        return outcomes(report)
    except ValueError as exc:
        raise ValueError(f"{role} report: {exc}") from exc


def compare(before, after, *, target=None, final=None):
    """Follow previous passes by exact pytest node ID. Never infer a missing result."""
    old, new = read_outcomes(before, "before"), read_outcomes(after, "after")
    checked = {name for name, status in old.items() if status == "passed"}
    if target is not None:
        reference = read_outcomes(target, "target")
        checked = {name for name in checked if reference.get(name) == "passed"}
    lost = {name for name in checked if new.get(name) == "failed"}
    retained = sum(new.get(name) == "passed" for name in checked)
    unobserved = sum(new.get(name) is None for name in checked)
    if len(checked) != retained + len(lost) + unobserved:
        raise ValueError("prior passes do not partition into the three outcomes")
    result = {
        "roster_changed": old.keys() != new.keys(),
        "checked": len(checked),
        "retained": retained,
        "failed_calls": len(lost),
        "unobserved": unobserved,
        "failed_id_sha256": sorted(
            hashlib.sha256(name.encode("utf-8")).hexdigest() for name in lost
        ),
    }
    if final is not None:
        last = read_outcomes(final, "final")
        result["final_passes"] = sum(last.get(name) == "passed" for name in lost)
        result["final_failures"] = sum(last.get(name) == "failed" for name in lost)
        result["final_unobserved"] = sum(last.get(name) is None for name in lost)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="earlier test_report.json")
    parser.add_argument("after", type=Path, help="next test_report.json")
    parser.add_argument("--target", type=Path, help="restrict to target passes")
    parser.add_argument("--final", type=Path, help="follow failed calls at the last step")
    paths = vars(parser.parse_args())
    reports = {}
    for label, path in paths.items():
        if path is None:
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parser.error(f"cannot read {label} as a JSON report")
        if not isinstance(report, dict):
            parser.error(f"expected a JSON object for {label}")
        reports[label] = report
    try:
        result = compare(**reports)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
