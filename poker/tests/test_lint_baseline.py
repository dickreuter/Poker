import json
import subprocess
import unittest
from unittest.mock import patch

from poker.tools.lint_baseline import (
    base_ref, diagnostic_key, line_mapping, new_findings, run_pylint,
)


def finding(path="poker/app.py", symbol="unused-variable", obj="work",
            message="Unused variable 'value'", line=1):
    return {
        "path": path, "symbol": symbol, "obj": obj,
        "message": message, "line": line,
    }


class TestLintBaseline(unittest.TestCase):
    def test_existing_finding_can_move_without_becoming_new(self):
        baseline = [finding(path="poker\\app.py", line=3)]
        current = [finding(path="poker/app.py", line=30)]
        self.assertFalse(new_findings(baseline, current, {"poker/app.py": {3: 30}}))

    def test_replacing_an_old_finding_with_another_is_new(self):
        baseline = [finding(line=3)]
        current = [finding(line=30)]
        self.assertEqual(sum(new_findings(baseline, current, {"poker/app.py": {}}).values()), 1)

    def test_line_mapping_preserves_unchanged_lines(self):
        old = b"first\nwarning\nlast\n"
        new = b"inserted\nfirst\nwarning\nlast\n"
        self.assertEqual(line_mapping(old, new), {1: 2, 2: 3, 3: 4})

    def test_additional_identical_findings_are_detected(self):
        baseline = [finding()]
        current = [finding(line=1), finding(line=10)]
        self.assertEqual(sum(new_findings(baseline, current).values()), 1)

    def test_findings_in_different_functions_are_distinct(self):
        self.assertEqual(
            sum(new_findings([finding(obj="old")], [finding(obj="new")]).values()), 1
        )

    def test_duplicate_code_line_changes_do_not_create_new_findings(self):
        old = finding(symbol="duplicate-code",
                      message="Similar lines\n==poker.a:[1:8]\n==poker.b:[4:11]\nold")
        new = finding(symbol="duplicate-code",
                      message="Similar lines\n==poker.a:[5:12]\n==poker.b:[8:15]\nnew")
        self.assertEqual(diagnostic_key(old), diagnostic_key(new))

    def test_splitting_an_existing_duplicate_block_is_not_new(self):
        old = finding(symbol="duplicate-code",
                      message="Similar lines\n==poker.app.engine:[0:10]\n"
                              "==poker.app.reader:[0:10]")
        first = finding(symbol="duplicate-code",
                        message="Similar lines\n==poker.app.engine:[0:4]\n"
                                "==poker.app.reader:[0:4]")
        second = finding(symbol="duplicate-code",
                         message="Similar lines\n==poker.app.engine:[4:10]\n"
                                 "==poker.app.reader:[4:10]")
        self.assertFalse(new_findings([old], [first, second]))

    def test_new_duplicate_lines_are_detected(self):
        old = finding(symbol="duplicate-code",
                      message="Similar lines\n==poker.app.engine:[0:4]\n"
                              "==poker.app.reader:[0:4]")
        new = finding(symbol="duplicate-code",
                      message="Similar lines\n==poker.app.engine:[0:5]\n"
                              "==poker.app.reader:[0:5]")
        self.assertEqual(sum(new_findings([old], [new]).values()), 1)

    def test_base_ref_uses_event_or_default_branch_for_new_branches(self):
        self.assertEqual(base_ref({"LINT_BASE_REF": "abc123"}), "abc123")
        self.assertEqual(base_ref({"LINT_BASE_REF": "0" * 40,
                                   "LINT_DEFAULT_BRANCH": "main"}), "origin/main")
        with self.assertRaises(ValueError):
            base_ref({"LINT_BASE_REF": "--invalid"})

    @patch("poker.tools.lint_baseline.subprocess.run")
    def test_linter_crashes_and_invalid_output_fail_explicitly(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "", "")
        with self.assertRaises(RuntimeError):
            run_pylint(".", "config")
        run.return_value = subprocess.CompletedProcess([], 2, "not json", "")
        with self.assertRaises(RuntimeError):
            run_pylint(".", "config")
        run.return_value = subprocess.CompletedProcess([], 2, json.dumps([finding()]), "")
        self.assertEqual(run_pylint(".", "config"), [finding()])


if __name__ == "__main__":
    unittest.main()
