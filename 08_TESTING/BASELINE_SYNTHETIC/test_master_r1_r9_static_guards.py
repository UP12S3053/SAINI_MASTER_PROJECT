# -*- coding: utf-8 -*-
"""Offline static guards for MASTER R1–R9 completion (no Runtime / no OS apply).

Asserts that active offline development paths stay free of WinDLL calls,
except the known Student Master Windows file-lock residual which remains
OPEN/documented and is not treated as Mode-E closure.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEVELOPING = ROOT / "02_SOURCE_CODE" / "DEVELOPING"

ACTIVE_NO_WINDLL = (
    DEVELOPING / "CSV_SYNC",
    DEVELOPING / "EDUNEXA_PLATFORM",
    DEVELOPING / "EDUNEXA_SAFE_UTILITIES",
    DEVELOPING / "PROJECT_GOVERNANCE",
)

KNOWN_SM_WINDLL = (
    DEVELOPING / "STUDENT_MASTER" / "student_master_writer.py",
    251,
)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _windll_calls(path: Path) -> list[tuple[int, str]]:
    source = _read_text(path)
    tree = ast.parse(source, filename=str(path))
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        label = None
        if isinstance(func, ast.Attribute) and func.attr in {"WinDLL", "CDLL"}:
            label = func.attr
        elif (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Attribute)
            and func.value.attr in {"windll", "cdll"}
        ):
            label = f"{func.value.attr}.{func.attr}"
        elif isinstance(func, ast.Name) and func.id in {"WinDLL", "CDLL"}:
            label = func.id
        if label:
            hits.append((node.lineno, label))
    return hits


class MasterR1R9StaticGuardTests(unittest.TestCase):
    def test_active_offline_paths_have_no_windll(self):
        violations: list[str] = []
        for base in ACTIVE_NO_WINDLL:
            self.assertTrue(base.is_dir(), f"missing active path: {base}")
            for path in base.rglob("*.py"):
                for lineno, label in _windll_calls(path):
                    rel = path.relative_to(ROOT).as_posix()
                    violations.append(f"{rel}:{lineno}:{label}")
        self.assertEqual(violations, [], "WinDLL residual in active offline paths:\n" + "\n".join(violations))

    def test_csv_pid_alive_is_fail_closed_without_native(self):
        safety = DEVELOPING / "CSV_SYNC" / "edunexa_csv" / "safety.py"
        source = _read_text(safety)
        self.assertIn("def pid_alive", source)
        self.assertEqual(_windll_calls(safety), [])
        tree = ast.parse(source, filename=str(safety))
        names = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name)
        }
        self.assertNotIn("OpenProcess", names)
        self.assertNotIn("GetExitCodeProcess", names)

    def test_safe_utilities_reparse_probe_refuses_windll(self):
        path = DEVELOPING / "EDUNEXA_SAFE_UTILITIES" / "safe_utilities.py"
        source = _read_text(path)
        self.assertIn("reparse_check_indeterminate_no_windll", source)
        self.assertEqual(_windll_calls(path), [])

    def test_student_master_windll_residual_is_inventory_known(self):
        path, expected_line = KNOWN_SM_WINDLL
        hits = _windll_calls(path)
        self.assertEqual(hits, [(expected_line, "WinDLL")])


if __name__ == "__main__":
    unittest.main()
