"""Reproduce the combined root + tests/ suite (GUI is explicit opt-in)."""
import argparse
import os
from pathlib import Path
import sys
import unittest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gui", action="store_true", help="Run real Tk tests in a graphical session.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    os.environ["NEIROSET_GUI_TESTS"] = "1" if args.gui else "0"
    project = Path(__file__).resolve().parent
    suite = unittest.TestSuite()
    # tests/ intentionally is not a package; discover it as a separate root.
    suite.addTests(unittest.TestLoader().discover(str(project), pattern="test_*.py",
                                                top_level_dir=str(project)))
    suite.addTests(unittest.TestLoader().discover(str(project / "tests"), pattern="test_*.py",
                                                top_level_dir=str(project / "tests")))
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
