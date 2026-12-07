#!/usr/bin/env python3
"""Regenerate hidden_tests/manifest.json (test counts and category weights).

Run this only if you add or remove tests. It collects the tests using the
reference solution, so reference/ledgerline.py must be present.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CATEGORIES = {
    "test_01_values.py": ("Values, refs and display", 10),
    "test_02_parser.py": ("Parser and precedence", 15),
    "test_03_semantics.py": ("Evaluation semantics", 15),
    "test_04_functions.py": ("Functions", 15),
    "test_05_dependencies.py": ("Dependencies and cycles", 15),
    "test_06_structural.py": ("Row insert/delete rewriting", 12),
    "test_07_undo.py": ("Undo, redo, transactions", 10),
    "test_08_performance.py": ("Robustness and performance", 8),
}


def count(path: Path) -> int:
    env = {"PYTHONPATH": str(ROOT / "reference"), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    out = subprocess.run([sys.executable, "-m", "pytest", str(path), "--collect-only", "-q",
                          "-p", "no:cacheprovider", "-o", "addopts=", f"--rootdir={path.parent}"],
                         capture_output=True, text=True, env=env, cwd=str(path.parent)).stdout
    return sum(1 for line in out.splitlines() if "::" in line)


def main():
    manifest = {"public": {"count": count(ROOT / "task" / "public_tests" / "test_public.py")}, "hidden": {}}
    for fname, (cat, weight) in CATEGORIES.items():
        manifest["hidden"][fname] = {"category": cat, "weight": weight,
                                     "count": count(ROOT / "hidden_tests" / fname),
                                     "perf": fname == "test_08_performance.py"}
    (ROOT / "hidden_tests" / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
