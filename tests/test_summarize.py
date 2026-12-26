"""Invalid iteration logs must not add a row or shift later task IDs."""

import importlib
import io
import sys
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

# The benchmark reads command line arguments at import time.
with patch.object(sys, "argv", ["test", "--docker.storage_disk", "offline"]):
    with redirect_stdout(io.StringIO()):
        summary = importlib.import_module("swe_ci.benchmark.summarize")


RESOLVED = '{"gap":1,"pytest":{"passed":1}}\n{"gap":0,"pytest":{"passed":2}}\n'
REGRESSED = '{"gap":1,"pytest":{"passed":1}}\n{"gap":2,"pytest":{}}\n'


class TestSummarize(unittest.TestCase):
    def summarize(self, logs):
        config = SimpleNamespace(
            save_root_dir=".", splitting="sample", experiment_name="run",
            evolve=SimpleNamespace(max_epoch=2),
        )
        with TemporaryDirectory() as root, chdir(root):
            Path("metadata").mkdir()
            Path("metadata/sample.csv").write_text(
                "task_id\n" + "\n".join(logs) + "\n", encoding="utf-8"
            )
            for task_id, content in logs.items():
                folder = Path("experiments/run") / task_id
                folder.mkdir(parents=True)
                if content is not None:
                    (folder / "iteration.jsonl").write_text(content, encoding="utf-8")
            with patch.object(summary, "CONFIG", config), patch.object(
                summary, "show_results"
            ) as show, redirect_stdout(io.StringIO()) as output:
                summary.summarize()
        return show, output.getvalue()

    def test_first_log_missing(self):
        show, _ = self.summarize({"missing": None, "good": RESOLVED})
        self.assertEqual(show.call_args.args[1], ["good"])
        self.assertEqual(len(show.call_args.args[2]), 1)

    def test_bad_middle_log_neither_duplicates_nor_shifts_results(self):
        show, output = self.summarize({"a": RESOLVED, "bad": "{", "c": REGRESSED})
        name, ids, rows = show.call_args.args
        self.assertEqual((name, ids), ("run", ["a", "c"]))
        self.assertEqual([row["Resolved"] for row in rows], [1.0, 0.0])
        self.assertIn("bad/iteration.jsonl", output)
        self.assertIn("Total tasks: 3, available: 2", output)

    def test_no_valid_logs(self):
        show, output = self.summarize({"empty": "", "missing": None})
        show.assert_not_called()
        self.assertIn("Total tasks: 2, available: 0", output)

    def test_valid_logs_are_unchanged(self):
        show, _ = self.summarize({"a": RESOLVED, "b": REGRESSED})
        name, ids, rows = show.call_args.args
        self.assertEqual((name, ids), ("run", ["a", "b"]))
        self.assertEqual(rows, [
            summary.metrics_func(1, 2, [2], 2),
            summary.metrics_func(1, 2, [0], 2),
        ])
