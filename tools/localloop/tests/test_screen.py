"""tools/screen.py: the screen names the rules a page trips, and honours a template's intended-error step."""
from __future__ import annotations

import argparse
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import localloop  # noqa: E402

spec = importlib.util.spec_from_file_location("localloop_screen", ROOT / "tools" / "screen.py")
screen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screen)
TASK = localloop.load_task("wargames-tutorials")(ROOT / "tests" / "fixtures" / "site", argparse.Namespace(mode="templates"))
T = sys.modules["localloop_task_wargames_tutorials"]
ERROR = "sha256sum: WARNING: 1 computed checksum did NOT match"


def page(outputs: list[str], prose: str = "You check a download.", template: str = "check-before-you-unpack") -> str:
    steps = []
    for n, out in enumerate(outputs, 1):
        steps.append(f"**Step {n}: a step.** {prose}\n\n```bash\nsha256sum -c pkg.sha256\n```\n")
        if out:
            steps.append(f"```text\n{out}\n```\n")
    stamp = f"<!-- tutorial:generated loop=localloop task=wargames-tutorials model=m input=000000000000 template={template} -->"
    return "### Tutorial: check a download\n\n" + "\n".join(steps) + f"\n{stamp}\n\n</section>\n"


class Screen(unittest.TestCase):
    def test_a_clean_page_trips_nothing(self):
        self.assertEqual(screen.rules_tripped(TASK, T, page(["a", "b", "c", "pkg.tar.gz: OK"])), [])

    def test_an_error_is_allowed_only_where_the_template_allows_it(self):
        self.assertEqual(screen.rules_tripped(TASK, T, page(["a", "b", "c", ERROR])), [])  # step 4 has allow_error
        self.assertEqual(screen.rules_tripped(TASK, T, page(["a", ERROR, "c", "d"])), ["an error in what step 2 printed"])
        self.assertEqual(screen.rules_tripped(TASK, T, page(["a", "b", "c", ERROR], template="odd-file-names")), ["an error in what step 4 printed"])

    def test_a_silent_step_does_not_shift_the_count(self):
        self.assertEqual(screen.rules_tripped(TASK, T, page(["", "b", "", ERROR])), [])

    def test_words_rules_are_named_not_quoted(self):
        names = screen.rules_tripped(TASK, T, page(["a", "b"], prose="The corrected command shows it."))
        self.assertEqual(names, ["repair talk in the prose"])


if __name__ == "__main__":
    unittest.main()
