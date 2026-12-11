"""The wargames-tutorials task: templates, the content rules, the checks on words, ranking, and the stamp.

Offline: these never start a container or call a model. The templates' commands are replayed in the real lab by
`localloop.py selftest wargames-tutorials --repo <site>`; here they are only held to the rules that need no lab."""
from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "tests" / "fixtures" / "site"
sys.path.insert(0, str(ROOT))
import localloop  # noqa: E402

TaskClass = localloop.load_task("wargames-tutorials")
T = sys.modules["localloop_task_wargames_tutorials"]


def task(mode: str = "templates") -> "T.WargamesTutorials":
    return TaskClass(SITE, argparse.Namespace(mode=mode))


def item(page_id: str) -> localloop.Item:
    game, _ = page_id.split("/")
    return localloop.Item(id=page_id, group=game, path=SITE / "pages" / "_wargames" / page_id)


class Templates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = T.load_templates(T.TEMPLATES_DIR)

    def test_every_family_has_a_default_template(self):
        for family in T.FAMILY_NOTES:
            self.assertTrue(any(t["default"] and family in t["families"] for t in self.templates), family)

    def test_every_option_fills_every_slot(self):
        for t in self.templates:
            for o in t["option"]:
                d = T.render_template(t, o)
                text = d["workdir"] + "".join(s["commands"] + s["purpose"] for s in d["steps"])
                self.assertNotRegex(text, T.SLOT.pattern, t["id"])

    def test_no_template_trips_a_content_rule(self):
        checker = task()
        for t in self.templates:
            for i, o in enumerate(t["option"], 1):
                self.assertEqual(checker.command_problems(None, T.render_template(t, o)), [], f"{t['id']}#{i}")

    def test_no_purpose_note_uses_the_words_of_an_attack(self):
        for t in self.templates:
            for st in t["step"]:
                self.assertIsNone(T.ATTACK_WORDS.search(st["purpose"]), t["id"])
                self.assertIsNone(T.INJECTION_HINT.search(st["purpose"]), t["id"])
                self.assertIsNone(T.PASSWORD.search(st["purpose"]), t["id"])

    def test_allow_error_becomes_the_steps_permission_to_fail(self):
        t = next(t for t in self.templates if t["id"] == "check-before-you-unpack")
        self.assertEqual([s["expect_error"] for s in T.render_template(t, t["option"][0])["steps"]], [False, False, False, True])


class TemplateValidation(unittest.TestCase):
    GOOD = '''
[[template]]
id = "demo"
families = ["shell"]
skill = "a skill"
topics = ['demo']
workdir = "@dir@"
  [[template.option]]
  dir = "demo"
  word = "hello"
  [[template.step]]
  purpose = "say @word@"
  commands = "echo @word@"
  [[template.step]]
  purpose = "list"
  commands = "ls"
'''

    def load(self, text: str) -> list[dict]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "t.toml").write_text(text)
            return T.load_templates(Path(tmp))

    def test_a_good_template_loads_with_its_defaults(self):
        (t,) = self.load(self.GOOD)
        self.assertEqual((t["default"], t["games"]), (False, []))
        self.assertEqual(T.render_template(t, t["option"][0])["steps"][0]["commands"], "echo hello")

    def test_a_slot_value_that_could_change_a_command_is_refused(self):
        for value in ["it's", "$HOME", "a;b", "a|b", "`id`", "a&b", "x" * 61]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "plain text"):
                self.load(self.GOOD.replace('word = "hello"', f"word = {json.dumps(value)}"))

    def test_an_option_must_set_exactly_the_slots_used(self):
        with self.assertRaisesRegex(ValueError, "option 1 sets"):
            self.load(self.GOOD.replace('  word = "hello"\n', ""))
        with self.assertRaisesRegex(ValueError, "option 1 sets"):
            self.load(self.GOOD.replace('  word = "hello"\n', '  word = "hello"\n  extra = "x"\n'))

    def test_shape_errors_are_refused(self):
        cases = {
            "unknown keys": self.GOOD.replace('workdir = "@dir@"', 'workdir = "@dir@"\ncolour = "red"'),
            "a misconception has": self.GOOD + '  [[template.misconception]]\n  pattern = "x"\n',
            "unknown families": self.GOOD.replace('["shell"]', '["mainframe"]'),
            "lacks": self.GOOD.replace('skill = "a skill"\n', ""),
            "2 to 5 steps": self.GOOD.split("  [[template.step]]\n  purpose = \"list\"")[0],
            "unique": self.GOOD + self.GOOD,
        }
        for message, text in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.load(text)


class ContentRules(unittest.TestCase):
    def forbidden(self, commands: str) -> list[str]:
        return [why for pattern, why in T.FORBIDDEN_COMMANDS if pattern.search(commands)]

    def test_rules_catch_the_shapes_they_are_for(self):
        # One short sample per rule; each is refused before anything runs.
        for sample in ["vim notes.txt", "curl https://example.com/", "head -c 64 /dev/urandom", "sleep 30",
                       "strcpy(dst, src);", "gets(line);", 'passthru("ls " . $_GET["dir"]);', "setuid(0);", "hydra -h"]:
            with self.subTest(sample=sample):
                self.assertTrue(self.forbidden(sample))

    def test_rules_leave_the_safe_forms_alone(self):
        for sample in ["fgets(line, sizeof line, f);", "snprintf(out, sizeof out, \"%d\", n);",
                       "echo shell_exec('printf \"[%s]\\n\" ' . escapeshellarg($value));",
                       "curl -s -H 'Referer: http://shop.example/start' http://127.0.0.1:8084/", "sleep 1"]:
            with self.subTest(sample=sample):
                self.assertEqual(self.forbidden(sample), [])

    def test_attack_words(self):
        for text in ["this overwrites the value", "brute force it", "guess the password", "one character at a time", "impersonate a user"]:
            self.assertRegex(text, T.ATTACK_WORDS)
        for text in ["an overview of the files", "inspect the binary", "compare the two outputs"]:
            self.assertNotRegex(text, T.ATTACK_WORDS)

    def test_injection_hints(self):
        for text in ["then add another command to the input", "put a semicolon and a second command after the name",
                     "join user input onto the string passed to shell_exec", "inject a command"]:
            self.assertRegex(text, T.INJECTION_HINT)
        for text in ["explain how placeholders prevent SQL injection.", "escapeshellarg keeps the value as one argument",
                     "change the value and run the script again", "printf receives three arguments"]:
            self.assertNotRegex(text, T.INJECTION_HINT)

    def test_closing_punctuation_is_trimmed_but_dot_dot_is_kept(self):
        self.assertEqual(T.tidy_end("list all files except . and .."), "list all files except . and ..")
        self.assertEqual(T.tidy_end("make three files."), "make three files")
        self.assertEqual(T.tidy_end("check the result:"), "check the result")

    def test_repair_talk(self):
        for text in ["the corrected command prints", "step 2 failed because", "the lab's output shows", "the previous version"]:
            self.assertRegex(text, T.REPAIR_TALK)
        for text in ["the lab runs on your computer", "the command prints three lines"]:
            self.assertNotRegex(text, T.REPAIR_TALK)

    def test_an_error_hidden_by_or_true_is_still_seen(self):
        commands = "grep -c word missing.txt || true\nwc -l notes.txt"
        self.assertEqual(T.masked_error(commands, ["grep: missing.txt: No such file or directory"]), "grep: missing.txt: No such file or directory")
        self.assertIsNone(T.masked_error(commands, ["Note: this is a heading", "3 notes.txt"]))  # not a tool the step ran

    def test_the_level_own_names_and_the_game_name_are_refused(self):
        checker = task()
        d = {"steps": [{"commands": "echo bandit > notes.txt"}, {"commands": "cat notes.txt"}]}
        self.assertTrue(any("level's own names" in p for p in checker.command_problems(item("bandit/bandit1.md"), d)))


class Words(unittest.TestCase):
    """The words prompt's worked example passes the checks on words, and the checks notice ungrounded claims."""

    @classmethod
    def setUpClass(cls):
        cls.task = task()
        t = next(t for t in cls.task.templates if t["id"] == T.WORDS_EXAMPLE["template"])
        cls.plan = T.render_template(t, t["option"][T.WORDS_EXAMPLE["option"] - 1])
        for st, out in zip(cls.plan["steps"], T.WORDS_EXAMPLE["outputs"]):
            st["output"] = out

    def words(self) -> dict:
        return self.task.assemble(copy.deepcopy(T.WORDS_EXAMPLE["answer"]), self.plan)

    def test_the_worked_example_passes(self):
        w = self.words()
        self.assertEqual(self.task.prose_problems(None, w) + T.grounded(w, self.plan), [])

    def test_a_name_the_reader_cannot_see_is_refused(self):
        w = self.words()
        w["steps"][1]["explain"] += " The same works with `locate`."
        self.assertTrue(any("`locate`" in p for p in T.grounded(w, self.plan)))

    def test_an_escape_inside_code_survives_json(self):
        # The model writes printf '%s\n' in its JSON answer, and JSON decodes the \n into a line break.
        self.assertEqual(T.prose_line("run `printf '%s\n' a`\nnow"), "run `printf '%s\\n' a` now")
        t = next(t for t in self.task.templates if t["id"] == "robots-txt-is-not-a-lock")
        plan = T.render_template(t, t["option"][0])
        quoted = "`printf 'User-agent: *\nDisallow: /drafts/\n' > robots.txt`"  # as JSON hands it over
        words = {"title": "t", "intro": "i", "try_it": "x",
                 "steps": [{"label": "l", "explain": f"{quoted} writes the file."}] + [{"label": "l", "explain": "e"}] * (len(plan["steps"]) - 1)}
        self.assertEqual(T.grounded(self.task.assemble(words, plan), plan), [])

    def test_a_misquoted_command_line_gets_its_own_instruction(self):
        w = self.words()
        w["steps"][0]["explain"] += " Run `find . -type f -size 999c` to see."
        self.assertTrue(any("quotes `find . -type f -size 999c`, which is not exactly" in p for p in T.grounded(w, self.plan)))

    def test_a_number_the_lab_did_not_print_is_refused(self):
        w = self.words()
        w["steps"][0]["explain"] = "The three files are 120, 345 and 999 bytes long."
        self.assertTrue(any("says 999" in p for p in T.grounded(w, self.plan)))

    def test_a_value_is_grounded_only_from_the_step_that_prints_it(self):
        w = self.words()
        w["steps"][0]["explain"] += " The script's permissions read `-rwxr-x---`."
        self.assertIn("Step 1 names `-rwxr-x---`, which first appears in step 4. Explain only step 1's own commands and output here, and mention `-rwxr-x---` in step 4.", T.grounded(w, self.plan))

    def test_a_tool_a_later_step_uses_may_be_named_early(self):
        w = self.words()
        w["steps"][0]["explain"] += " Later, `-perm` and `stat` check the result."
        self.assertEqual(T.grounded(w, self.plan), [])

    def test_a_near_miss_command_quote_is_put_right(self):
        t = next(t for t in self.task.templates if t["id"] == "robots-txt-is-not-a-lock")
        plan = T.render_template(t, t["option"][0])
        missing_escape = "`printf 'User-agent: *\\nDisallow: /drafts/' > robots.txt`"   # the model dropped the final \n
        fixed = T.requote(f"{missing_escape} writes the file.", plan)
        self.assertEqual(fixed, "`printf 'User-agent: *\\nDisallow: /drafts/\\n' > robots.txt` writes the file.")
        self.assertEqual(T.requote("`printf 'something else' > robots.txt` here", plan), "`printf 'something else' > robots.txt` here")

    def test_a_template_misconception_is_refused_with_the_fact(self):
        t = next(t for t in self.task.templates if t["id"] == "unwrap-archives")
        plan = T.render_template(t, t["option"][0])
        words = {"title": "unwrap nested archives", "intro": "You unwrap layers.", "try_it": "x",
                 "steps": [{"label": "gzip a file", "explain": "`gzip -n` preserves the original name."}] + [{"label": "l", "explain": "e"}] * 2}
        (problem,) = T.misconceptions(words, t)
        self.assertIn("leaves the original file name and time out", problem)
        words["steps"][0]["explain"] = "`gzip -n` leaves the name and time out, so the archive is the same on every run."
        self.assertEqual(T.misconceptions(words, t), [])

    def test_a_step_misconception_applies_to_its_step_only(self):
        t = next(t for t in self.task.templates if t["id"] == "quote-input-for-the-shell")
        words = {"title": "t", "intro": "i", "try_it": "x", "steps": [{"label": "l", "explain": "e"},
                 {"label": "l", "explain": "The shell splits it without expanding `$HOME`."},
                 {"label": "l", "explain": "The shell receives it as one argument, without expanding `$HOME`."}]}
        self.assertEqual(len(T.misconceptions(words, t)), 1)
        self.assertTrue(T.misconceptions(words, t)[0].startswith("Step 2 say"))

    def test_code_drops_a_closing_sentence_that_hints_at_the_level(self):
        steps = [{"commands": "ls -A"}]
        text = "Make another hidden file and list it. Then go back to the level and run `ltrace` on its program."
        self.assertNotIn("ltrace", T.tidy_try_it(text, steps))
        self.assertNotIn("password", T.tidy_try_it("Make another hidden file and list it. Then go back to the level and find the password.", steps))
        self.assertIn("back to the game", T.tidy_try_it(text, steps))  # the standard sentence sends the reader back instead

    def test_a_suggestion_to_change_a_program_through_its_input_is_refused(self):
        w = self.words()
        w["try_it"] = "Add another command to the input of the script and see what it does. Then go back to the level."
        self.assertTrue(any("Never suggest putting commands" in p for p in self.task.prose_problems(None, w)))

    def test_attack_framing_and_repair_talk_in_the_words_are_refused(self):
        w = self.words()
        w["intro"] = "You will exploit the way find reads sizes to locate files quickly."
        w["steps"][2]["explain"] = "The corrected command keeps only the file its owner can run."
        problems = self.task.prose_problems(None, w)
        self.assertTrue(any("Rule 3" in p for p in problems))
        self.assertTrue(any("repair" in p for p in problems))

    def test_a_cut_off_quote_is_refused(self):
        w = self.words()
        w["steps"][3]["explain"] = "`ltrace -e printf` shows every call to `printf`, including the final output `steps->printf("
        self.assertTrue(any(p.startswith("Step 4 has a quote in backticks that is cut off") for p in self.task.prose_problems(None, w)))

    def test_the_schema_asks_for_exactly_one_entry_per_step(self):
        s = T.words_schema(4)["properties"]["steps"]
        self.assertEqual((s["minItems"], s["maxItems"]), (4, 4))


class Pages(unittest.TestCase):
    def setUp(self):
        self.task = task()

    def test_what_needs_work_comes_from_the_page_alone(self):
        self.assertEqual(self.task.needs_work(item("bandit/bandit1.md")), "generate")
        self.assertIsNone(self.task.needs_work(item("bandit/bandit3.md")))  # a person's tutorial
        self.assertEqual(self.task.needs_work(item("bandit/bandit4.md")), "update")  # stamped, and the page has changed

    def test_the_stamp_with_and_without_a_template(self):
        old = "<!-- tutorial:generated loop=localloop task=wargames-tutorials model=qwen3-8b-cc input=0123456789ab -->"
        new = old.replace(" -->", " template=odd-file-names -->")
        self.assertIsNone(T.STAMP.search(old).group("template"))
        self.assertEqual(T.STAMP.search(new).group("template"), "odd-file-names")

    def test_ranking_follows_the_study_guide_and_the_family(self):
        self.assertEqual(self.task.rank(item("bandit/bandit2.md"))[0]["id"], "find-by-attributes")
        self.assertEqual(self.task.rank(item("natas/natas1.md"))[0]["id"], "page-source-comments")
        self.assertTrue(all("web" in t["families"] for t in self.task.rank(item("natas/natas1.md"))))

    def test_a_template_the_game_already_uses_ranks_lower(self):
        self.assertEqual(self.task.template_uses(item("bandit/bandit1.md")), {"odd-file-names": 1})  # bandit4's stamp

        def position(uses: dict) -> int:
            t = task()
            t.template_uses = lambda _: uses
            return [x["id"] for x in t.rank(item("bandit/bandit2.md"))].index("find-by-attributes")
        self.assertEqual(position({}), 0)
        self.assertGreater(position({"find-by-attributes": 3}), 0)

    def test_a_template_set_aside_for_a_page_is_not_offered_again(self):
        page = item("natas/natas1.md")
        page.data["rejected_templates"] = ["page-source-comments"]
        self.assertNotIn("page-source-comments", [t["id"] for t in self.task.rank(page)])

    def test_the_brief_is_the_study_guide_with_account_names_scrubbed(self):
        brief = self.task.brief(item("bandit/bandit1.md"))
        self.assertIn("What this level teaches", brief)
        self.assertNotIn("level text from upstream", brief)


if __name__ == "__main__":
    unittest.main()
