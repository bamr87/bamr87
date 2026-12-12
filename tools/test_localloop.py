#!/usr/bin/env python3
"""localloop's offline tests (tools/localloop/tests), run the way python-tests.yml runs every
tools/test_*.py: as a script, so CI covers the loop with no list of its own to keep.

The suite needs no model server, no container and no network: a fake model and a small fixture
site stand in for both (tools/localloop/AGENTS.md). Anything that needs the real lab is the
task's `selftest`, which a person runs on the node.

    python3 tools/test_localloop.py        # from the hub root
"""
import sys
import unittest
from pathlib import Path

LOCALLOOP = Path(__file__).resolve().parent / "localloop"


def suite() -> unittest.TestSuite:
    return unittest.defaultTestLoader.discover(str(LOCALLOOP / "tests"), top_level_dir=str(LOCALLOOP))


if __name__ == "__main__":
    loaded = suite()
    if loaded.countTestCases() == 0:  # a discovery that finds nothing must fail, not pass silently
        sys.exit(f"no tests found under {LOCALLOOP / 'tests'}")
    result = unittest.TextTestRunner(verbosity=1).run(loaded)
    sys.exit(0 if result.wasSuccessful() else 1)
