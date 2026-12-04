"""Smoke test: run the hand-checkable regression inputs against every installed adapter."""
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "experiment" if (ROOT / "experiment").is_dir() else ROOT

if __name__ == "__main__":
    runpy.run_path(str(EXP / "tests" / "test_minimal_cases.py"), run_name="__main__")
