"""Compare adjacent SWE-CI pytest reports without changing benchmark scores."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def outcomes(report):
    """Index completed calls. Keep skipped tests and stage errors unclassified."""
    if report.get("exitcode") not in (0, 1):
        raise ValueError("expected pytest exit code 0 or 1")
    rows = report["tests"]
    counts = Counter(row["outcome"] for row in rows)
    summary = report["summary"]
    if len(rows) != summary["total"] or any(
        summary.get(key) != count for key, count in counts.items()
    ):
        raise ValueError("pytest summary does not match test records")
    result = {}
    for row in rows:
        name = row["nodeid"]
        if not isinstance(name, str) or not name or name in result:
            raise ValueError("expected a unique, non-empty node ID per test")
        status = row["outcome"]
        regular = (
            status in ("passed", "failed")
            and row.get("setup", {}).get("outcome") == "passed"
            and row.get("call", {}).get("outcome") == status
            and row.get("teardown", {}).get("outcome") == "passed"
        )
        result[name] = status if regular else None
    return result


def compare(before, after, *, target=None, final=None):
    """Follow previous passes by exact pytest node ID. Never infer a missing result."""
    old, new = outcomes(before), outcomes(after)
    checked = {name for name, status in old.items() if status == "passed"}
    if target is not None:
        reference = outcomes(target)
        checked = {name for name in checked if reference.get(name) == "passed"}
    lost = {name for name in checked if new.get(name) == "failed"}
    retained = sum(new.get(name) == "passed" for name in checked)
    result = {
        "roster_changed": old.keys() != new.keys(),
        "checked": len(checked),
        "retained": retained,
        "failed_calls": len(lost),
        "unobserved": len(checked) - retained - len(lost),
        "failed_id_sha256": sorted(
            hashlib.sha256(name.encode("utf-8")).hexdigest() for name in lost
        ),
    }
    if final is not None:
        last = outcomes(final)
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
        reports[label] = report
    try:
        result = compare(**reports)
    except (AttributeError, TypeError, KeyError, ValueError):
        parser.error("expected complete pytest reports with unique test IDs")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
