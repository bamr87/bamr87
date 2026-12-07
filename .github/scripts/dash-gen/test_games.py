#!/usr/bin/env python3
"""
Fixture + contract tests for the games registry and the weekly game rotation:
games.py, _data/games.yml, and the section the evolution planner (evolution.py)
adds to the brief of a repository that holds games.

Guards what makes "every game gets a turn" true rather than hoped for:

  * the rotation is deterministic, steps once per ISO week, and reaches every
    game of a repository in as many weeks as it has games;
  * a repository with no games gets a brief byte-identical to the one it got
    before games existed, so the loop's other targets cannot regress;
  * the brief for a game repository names ONE game, its documents and its gate,
    and fences off the others;
  * the shipped registry is well formed, names real projects, and every game
    repository it lists is opted in to the loop and fits under its cap.

Dependency-light — no network, no gh, no pytest. Needs only PyYAML:

    python3 .github/scripts/dash-gen/test_games.py
"""

from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evolution as ev  # noqa: E402
import games  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]

FIXTURE = {
    "schema": "games/v1",
    "repos": [
        {"project": "arcade", "kind": "arcade", "discover": "src/games/*/index.ts",
         "path": "src/games/{game}", "gate": "npm run build", "docs": ["AGENTS.md", "tools/play-{game}.mjs"],
         "games": ["pong", "snake", "tetra"]},
        {"project": "solo", "kind": "shell", "path": ".", "gate": "make test", "docs": ["README.md"],
         "games": ["solo"]},
    ],
}
MONDAY = dt.date(2026, 11, 16)

TARGET = {"name": "arcade", "nwo": "acme/arcade", "branch": "main", "category": "dev-tools",
          "repo_url": "https://github.com/acme/arcade", "stack": ["ts"], "status": "active",
          "description": "An arcade."}
PLAIN = {**TARGET, "name": "tool", "nwo": "acme/tool", "repo_url": "https://github.com/acme/tool"}
CFG = {**ev.DEFAULTS, "hub_owner": "acme"}
NOW = "2026-11-16 10:37 UTC"


class RotationTests(unittest.TestCase):
    def test_same_week_same_game(self):
        entry = FIXTURE["repos"][0]
        picks = {games.pick(entry, MONDAY + dt.timedelta(days=d))["game"] for d in range(7)}
        self.assertEqual(len(picks), 1, "a Monday run and a Thursday dispatch must agree")

    def test_next_week_next_game_and_every_game_gets_a_turn(self):
        entry = FIXTURE["repos"][0]
        order = [games.pick(entry, MONDAY + dt.timedelta(weeks=w))["game"] for w in range(3)]
        self.assertEqual(sorted(order), ["pong", "snake", "tetra"])
        self.assertEqual(games.pick(entry, MONDAY + dt.timedelta(weeks=3))["game"], order[0])

    def test_the_rotation_does_not_stall_across_a_new_year(self):
        entry = FIXTURE["repos"][0]
        late = dt.date(2026, 12, 21)
        seen = [games.pick(entry, late + dt.timedelta(weeks=w))["game"] for w in range(4)]
        for a, b in zip(seen, seen[1:]):
            self.assertNotEqual(a, b, "two weeks running on one game")

    def test_the_rotation_steps_once_across_a_52_week_year(self):
        entry = FIXTURE["repos"][0]
        last, first = dt.date(2027, 12, 27), dt.date(2028, 1, 3)
        self.assertEqual(last.isocalendar()[:2], (2027, 52))
        self.assertEqual(first.isocalendar()[:2], (2028, 1))
        self.assertEqual(games.week_number(first) - games.week_number(last), 1)
        a, b = (games.pick(entry, d)["index"] for d in (last, first))
        self.assertEqual((a + 1) % len(entry["games"]), b)

    def test_a_named_game_wins_over_the_rotation(self):
        entry = FIXTURE["repos"][0]
        chosen = games.pick(entry, MONDAY, "tetra")
        self.assertEqual((chosen["game"], chosen["chosen"]), ("tetra", True))
        with self.assertRaises(KeyError):
            games.pick(entry, MONDAY, "doom")

    def test_a_pick_fills_the_placeholders(self):
        chosen = games.pick(FIXTURE["repos"][0], MONDAY, "snake")
        self.assertEqual(chosen["path"], "src/games/snake")
        self.assertEqual(chosen["docs"], ["AGENTS.md", "tools/play-snake.mjs"])
        self.assertEqual(chosen["others"], ["pong", "tetra"])
        self.assertEqual(chosen["count"], 3)

    def test_a_single_game_repository_is_always_that_game(self):
        chosen = games.pick(FIXTURE["repos"][1], MONDAY)
        self.assertEqual((chosen["game"], chosen["path"], chosen["others"]), ("solo", ".", []))

    def test_the_schedule_shows_this_week_and_the_weeks_after(self):
        rows = games.schedule(FIXTURE, MONDAY, weeks=3)
        arcade = rows[0]
        self.assertEqual(arcade["project"], "arcade")
        self.assertEqual(len({arcade["this_week"], *arcade["next"]}), 3)
        self.assertEqual(arcade["weeks_per_cycle"], 3)


class RegistryTests(unittest.TestCase):
    def test_a_clean_registry_has_no_problems(self):
        self.assertEqual(games.problems(FIXTURE, {"arcade", "solo"}), [])

    def test_problems_are_named(self):
        bad = {"schema": "games/v0", "repos": [
            {"project": "ghost", "kind": "x", "path": "games", "gate": "make", "docs": ["a"],
             "games": ["One", "two", "two"]},
            {"project": "ghost", "kind": "x", "path": "g/{game}", "gate": "", "docs": ["a"], "games": ["a"]},
        ]}
        found = "\n".join(games.problems(bad, {"real"}))
        for needle in ("schema is", "not a project in the registry", "game name 'One'", "listed twice",
                       "needs {game}", "missing `gate`", "project listed twice"):
            self.assertIn(needle, found)

    def test_a_missing_file_is_an_empty_registry(self):
        data = games.load(Path(tempfile.gettempdir()) / "no-such-games.yml")
        self.assertEqual(data["repos"], [])
        self.assertIsNone(games.entry_for(data, "arcade"))

    def test_discovery_reads_a_checkout_and_drift_only_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("pong", "snake", "newcomer"):
                (root / "projects/arcade/src/games" / name).mkdir(parents=True)
                (root / "projects/arcade/src/games" / name / "index.ts").write_text("")
            registry = [{"name": "arcade", "submodule_path": "projects/arcade"},
                        {"name": "solo", "submodule_path": "projects/solo"}]
            entry = FIXTURE["repos"][0]
            self.assertEqual(games.discover(entry, root / "projects/arcade"), ["newcomer", "pong", "snake"])
            self.assertIsNone(games.discover(entry, root / "projects/absent"), "not checked out: nothing to say")
            self.assertIsNone(games.discover(FIXTURE["repos"][1], root), "no glob declared")
            notes = games.drift(FIXTURE, registry, root)
            self.assertEqual(notes, ["arcade: `newcomer` is in the checkout but not in games.yml",
                                     "arcade: `tetra` is in games.yml but not in the checkout"])

    def test_refresh_rewrites_only_the_games_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("pong", "zap"):
                (root / "projects/arcade/src/games" / name).mkdir(parents=True)
                (root / "projects/arcade/src/games" / name / "index.ts").write_text("")
            path = root / "games.yml"
            path.write_text("# keep me\nschema: games/v1\nrepos:\n  - project: arcade\n    kind: arcade\n"
                            "    discover: \"src/games/*/index.ts\"\n    path: \"src/games/{game}\"\n"
                            "    gate: \"npm run build\"\n    docs: [AGENTS.md]\n    games: [pong, snake]\n"
                            "  - project: solo\n    kind: shell\n    path: \".\"\n    gate: make\n"
                            "    docs: [README.md]\n    games: [solo]\n")
            result = games.refresh(path, [{"name": "arcade", "submodule_path": "projects/arcade"}], root)
            self.assertEqual(result, (["arcade: 2 game(s)"], []))
            text = path.read_text()
            self.assertIn("# keep me", text)
            self.assertIn("games: [pong, zap]", text)
            self.assertIn("games: [solo]", text, "another repository's list is untouched")
            self.assertEqual(games.refresh(path, [{"name": "arcade", "submodule_path": "projects/arcade"}], root), ([], []))

    def refresh_arcade(self, games_yaml: str, checkout: tuple[str, ...]) -> tuple[tuple, str]:
        """`refresh` on an arcade entry followed by another repository's, with these games checked out."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "projects/arcade").mkdir(parents=True)
            (root / "projects/arcade/README.md").write_text("")
            for name in checkout:
                (root / "projects/arcade/src/games" / name).mkdir(parents=True)
                (root / "projects/arcade/src/games" / name / "index.ts").write_text("")
            path = root / "games.yml"
            path.write_text("schema: games/v1\nrepos:\n  - project: arcade\n    discover: \"src/games/*/index.ts\"\n"
                            f"    games: {games_yaml}\n  - project: solo\n    path: \".\"\n    games: [solo]\n")
            return games.refresh(path, [{"name": "arcade", "submodule_path": "projects/arcade"}], root), path.read_text()

    def test_refresh_never_reaches_the_next_repository(self):
        (changed, failed), text = self.refresh_arcade("\n      - pong\n      - snake", ("pong", "zap"))
        self.assertEqual(changed, [])
        self.assertIn("edit it by hand: pong, zap", failed[0])
        self.assertIn("games: [solo]", text)

    def test_refresh_never_writes_an_empty_list(self):
        (changed, failed), text = self.refresh_arcade("[pong, snake]", ())
        self.assertEqual(changed, [])
        self.assertIn("list kept", failed[0])
        self.assertIn("games: [pong, snake]", text)

    def test_refresh_keeps_the_rotation_order(self):
        _, text = self.refresh_arcade("[snake, pong, tetra]", ("asteroids", "pong", "snake"))
        self.assertIn("games: [snake, pong, asteroids]", text)


class BriefTests(unittest.TestCase):
    def brief(self, target, registry=FIXTURE, game=""):
        chosen = ev.game_pick(target, registry, NOW, game)
        return ev.render_brief(target, CFG, None, ev.PROMPT_DIR_DEFAULT, "", NOW, chosen=chosen), chosen

    def test_a_repository_without_games_gets_the_brief_it_always_got(self):
        with_registry, chosen = self.brief(PLAIN)
        self.assertIsNone(chosen)
        without = ev.render_brief(PLAIN, CFG, None, ev.PROMPT_DIR_DEFAULT, "", NOW)
        self.assertEqual(with_registry, without)
        self.assertNotIn("Game focus", with_registry)

    def test_a_game_repository_is_given_one_game_its_documents_and_its_gate(self):
        text, chosen = self.brief(TARGET)
        self.assertIn("## Game focus for this run", text)
        self.assertIn(f"**{chosen['game']}** at `src/games/{chosen['game']}`", text)
        self.assertIn(f"`tools/play-{chosen['game']}.mjs`", text)
        self.assertIn("**Gate:** `npm run build`", text)
        self.assertIn("Never report a gate as passed that you did not run", text)
        self.assertIn("in the weekly rotation", text)
        for other in chosen["others"]:
            self.assertIn(f"`{other}`", text.split("**Not this run:**")[1].split("\n")[0])
        self.assertLess(text.index("## Game focus for this run"), text.index("## Goals"),
                        "the game is named before the general goals it narrows")

    def test_the_operator_can_name_the_game(self):
        text, chosen = self.brief(TARGET, game="tetra")
        self.assertEqual(chosen["game"], "tetra")
        self.assertIn("the operator chose it for this run", text)

    def test_a_game_named_for_another_repository_leaves_this_one_on_its_turn(self):
        _, chosen = self.brief(TARGET, game="solo")
        self.assertFalse(chosen["chosen"])
        self.assertIn(chosen["game"], FIXTURE["repos"][0]["games"])

    def test_a_named_game_nobody_in_the_run_holds_is_an_error(self):
        registry = [{**TARGET, "submodule_path": "projects/arcade", "auto_evolve": True},
                    {**TARGET, "name": "solo", "submodule_path": "projects/solo", "auto_evolve": True}]

        def plan(**kw):
            return ev.build_plan(registry, CFG, None, **{"gh": None, "now": NOW, "games": FIXTURE, **kw})[0]
        rows = {r["name"]: r["game"] for r in plan(game="tetra")["include"]}
        self.assertEqual(rows, {"arcade": "tetra", "solo": "solo"}, "the other repository keeps its turn")
        for kw, said in (({"game": "tetrs"}, "not in the games registry"),
                         ({"game": "solo", "target": "arcade"}, "it belongs to solo")):
            with self.assertRaisesRegex(ev.UnknownGame, said):
                plan(**kw)
        registry[0]["status"] = "archived"
        with self.assertRaisesRegex(ev.UnknownGame, "arcade holds it but is not in this run: archived"):
            plan(game="tetra")

    def test_an_operator_focus_outranks_the_rotation(self):
        """A dispatch can name a game only in `focus`; the section must not then forbid that game."""
        chosen = ev.game_pick(TARGET, FIXTURE, NOW)
        self.assertIn("The operator focus above wins", ev.render_brief(
            TARGET, CFG, None, ev.PROMPT_DIR_DEFAULT, "work on tetra", NOW, chosen=chosen))
        self.assertNotIn("operator focus above wins", self.brief(TARGET)[0])
        self.assertNotIn("operator focus above wins", games.render_focus(ev.game_pick(TARGET, FIXTURE, NOW, "tetra"), True))

    def test_the_plan_row_says_which_game_and_the_prompt_stays_last(self):
        registry = [{**TARGET, "submodule_path": "projects/arcade", "auto_evolve": True},
                    {**PLAIN, "submodule_path": "projects/tool", "auto_evolve": True}]
        plan, briefs = ev.build_plan(registry, CFG, None, gh=None, now=NOW, games=FIXTURE)
        rows = {row["name"]: row for row in plan["include"]}
        self.assertIn(rows["arcade"]["game"], FIXTURE["repos"][0]["games"])
        self.assertNotIn("game", rows["tool"])
        for row in plan["include"]:
            self.assertEqual(list(row)[-1], "prompt", "the matrix reads the prompt as the row's last key")
        self.assertIn("Game focus", briefs["evolution-workorder-arcade.md"])
        self.assertNotIn("Game focus", briefs["evolution-workorder-tool.md"])


class ShippedRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = games.load()
        cls.registry = yaml.safe_load((REPO_ROOT / "_data/projects.yml").read_text(encoding="utf-8"))
        cls.by_name = {row["name"]: row for row in cls.registry}

    def test_it_is_well_formed_and_names_real_projects(self):
        self.assertEqual(games.problems(self.data, set(self.by_name)), [])
        self.assertGreaterEqual(len(self.data["repos"]), 3)

    def test_every_game_repository_is_opted_in_to_the_loop(self):
        for entry in self.data["repos"]:
            row = self.by_name[entry["project"]]
            self.assertTrue(row.get("auto_evolve"), f"{entry['project']} lists games but the loop skips it")
            self.assertTrue(row.get("submodule_path"), entry["project"])

    def test_the_cap_admits_every_opted_in_repository(self):
        cfg = ev.load_config(REPO_ROOT / "_data/fleet.yml")
        selected, dropped = ev.select_targets(self.registry, cfg)
        selected_names = {t["name"] for t in selected}
        for entry in self.data["repos"]:
            self.assertIn(entry["project"], selected_names,
                          f"{entry['project']} is dropped by evolution.max_targets: {dropped}")

    def test_each_game_repository_has_a_gate_and_documents(self):
        for entry in self.data["repos"]:
            chosen = games.pick(entry, MONDAY)
            self.assertTrue(chosen["gate"].strip())
            self.assertTrue(chosen["docs"])
            self.assertNotIn("{game}", chosen["gate"] + chosen["path"] + "".join(chosen["docs"]))

    def test_the_shipped_plan_gives_every_game_repository_a_game(self):
        cfg = ev.load_config(REPO_ROOT / "_data/fleet.yml")
        plan, briefs = ev.build_plan(self.registry, cfg, None, gh=None, now=NOW, games=self.data)
        rows = {row["name"]: row for row in plan["include"]}
        for entry in self.data["repos"]:
            self.assertIn(rows[entry["project"]]["game"], entry["games"])
            self.assertIn("## Game focus for this run", briefs[f"evolution-workorder-{entry['project']}.md"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
