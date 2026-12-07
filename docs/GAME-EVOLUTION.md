# Game Evolution

> The weekly evolution loop's game rotation: in a repository that holds games, each pass improves one game, a different one every week, so every game in the fleet takes its turn.

[Repo evolution](EVOLUTION.md) improves one repository per pass. For a repository that holds games that unit is too coarse: "improve godotgo" lands on whichever game the agent happens to open, and the others never get a turn. This is not a second loop. It is the same weekly loop, with the same agent, prompt, caps, switch and draft pull request, given a finer unit of work for the repositories that need one.

| | | |
| --- | --- | --- |
| **Registry** | [`_data/games.yml`](../_data/games.yml) | every repository that holds games, and its games |
| **Rotation and brief section** | [`.github/scripts/dash-gen/games.py`](../.github/scripts/dash-gen/games.py) | `dash-gen games` / `tools/dash gen games` |
| **Where it plugs in** | [`.github/scripts/dash-gen/evolution.py`](../.github/scripts/dash-gen/evolution.py) | `dash-gen targets` adds a *Game focus* section to the brief |
| **The loop that runs it** | [`.github/workflows/repo-evolution.yml`](../.github/workflows/repo-evolution.yml) | weekly Mon 10:37 UTC + dispatch, unchanged |
| **Opt-in** | [`_data/projects.yml`](../_data/projects.yml) → `auto_evolve: true` | per repository, as for every evolution target |
| **Console** | Loops → *Repo evolution* → **Show the game rotation** | the `games` plan op |
| **Tests** | `python3 .github/scripts/dash-gen/test_games.py` | no network, no pytest |

## How a week goes

1. **The planner picks one game per game repository.** `dash-gen targets` selects the opted-in repositories as it always has. For each one listed in `_data/games.yml` it asks `games.pick()` for this week's game: the repository's games in registry order, stepping one place each ISO week. A run on Monday and a dispatch on Thursday pick the same game.
2. **The brief names the game.** A *Game focus for this run* section goes into that repository's brief, before the general goals it narrows: the game and its directory, the game's own documents to read first, its gate, what one pass on a game is, and the repository's other games, fenced off. A repository with no games gets the brief it always got, byte for byte.
3. **The agent improves that game.** One small, complete improvement, chosen in this order: a direction the game's own contributing document lists, a reproducible bug, behaviour no test holds, a document that no longer matches the code. The workflow prompt's hard rules are untouched, so the pass is still surgical, still stays out of the doctor's and the issue pipeline's lanes, and still never commits or pushes.
4. **The workflow opens one draft pull request** in the game's repository, as for any evolution target. One open evolution pull request per repository is still the backpressure: a game repository whose last pass is unreviewed is skipped that week, and the rotation moves on regardless, so a stalled review costs that game its turn, not the queue its order.

## The registry

```yaml
- project: godotgo                  # its name in _data/projects.yml
  kind: godot                       # a label for people
  discover: "games/*/project.godot" # how --check and --refresh find games in a checkout
  path: "games/{game}"              # where one game lives
  gate: "tools/verify.sh {game}"    # what must pass
  docs:                             # what the agent reads first; the game's own documents win
    - "games/{game}/CONTRIBUTING.md"
    - "games/{game}/README.md"
    - "docs/authoring-games.md"
  games: [cascade, leap, orb-run, shift, swarm, shellkeep]
```

The games are **listed**, not discovered at plan time: the planner runs in CI on a hub checkout that has no submodules. `discover` exists so the list can be checked against a checkout and rewritten from one.

| Today | Games | A full cycle |
| --- | --- | --- |
| `godotgo` | 6 Godot sample games | 6 weeks |
| `rewind-arcade` | 19 browser recreations | 19 weeks |
| `bashcrawl` | the repository is the game | every week |

## What makes a game ready for the loop

The agent starts from the game's own documents, so what the loop can do for a game is bounded by what the game says about itself. A game is ready when its repository has:

- a **gate**: one command that says whether the game still works;
- a **contributing document** with the rules that must keep holding, a recipe for each kind of change, and a short list of where the game should go next. godotgo's `games/shellkeep/CONTRIBUTING.md` is the model, and its `docs/authoring-games.md` states the convention;
- **tests** the gate runs, so that "one improvement with the test that proves it" has somewhere to put the test.

A game without a contributing document still gets its turn: the agent falls back to the next document in `docs:` and to bugs, missing tests and stale documentation.

## Commands

```bash
tools/dash gen games                                  # this week's game per repository, and the next three
tools/dash gen games --weeks 8 --date 2027-01-04      # further ahead, or as of another day
tools/dash gen games --json                           # the same, as data
tools/dash gen games --check                          # the registry is well formed; checkout drift only warns
tools/dash gen games --refresh                        # rewrite each games: list from its checked-out submodule
tools/dash gen targets --target godotgo --no-dedupe   # preview the brief, Game focus section included
tools/dash gen targets --target godotgo --game shellkeep --no-dedupe   # the same, for a game you name
tools/dash loop run repo-evolution --target godotgo   # one capped local attempt on this week's game
tools/dash evolve --repo godotgo                      # dispatch the CI pass for that repository now
```

`--game` is a planner flag for previews and local plans. The workflow has no input for it; to steer a dispatched run to one game, name it in the `focus` input, which is quoted into the brief above the game section: that section then tells the agent the focus wins over the week's turn. A `--game` that no target of the run holds is an error (exit 2), never a quiet return to the rotation.

## Adding a game, or a repository of games

- **A new game in a listed repository:** add it to that repository's `games:` list, or run `tools/dash gen games --refresh` with the submodule checked out: new games go last, and an entry it cannot rewrite is reported and left alone (exit 1). `--check` warns while a checkout and the list disagree.
- **A new repository of games:** add an entry to `_data/games.yml`, set `auto_evolve: true` on the project in `_data/projects.yml`, and make sure `evolution.max_targets` in `_data/fleet.yml` still admits every opted-in repository. `test_games.py` fails if a listed repository is not opted in or would be dropped by the cap.
- **Taking a repository out:** set `auto_evolve: false`. Its entry here can stay; this file says how a game is found, read and verified, never whether the loop runs.

## What it costs

Nothing new per pass: a game pass is an evolution pass, with the same model, turn cap and `$20` call-site cap ([EVOLUTION.md](EVOLUTION.md#configuration)). What changed is the number of passes. Opting in the three game repositories raised `evolution.max_targets` from 6 to 9, so the weekly run's worst case is nine capped passes instead of six (API-equivalent, an estimate). Lower the cap or opt a repository out to shrink it; `vars.REPO_EVOLUTION_ENABLED` stops the whole loop.

## Limits

- **The agent cannot always run a game's gate.** The step's allowlist grants package managers, interpreters and `make`, not arbitrary scripts, and the runner has no game engine. `npm run build --prefix arcade` and `make test` run; godotgo's `tools/verify.sh` does not. The brief tells the agent to say so rather than claim a pass, and the draft pull request's own CI runs the gate, which is the check that counts.
- **One game per repository per week.** Nineteen arcade games take nineteen weeks to cycle. That is deliberate while every pass is a pull request somebody has to read; a faster cycle means a higher cap and more review, not a different mechanism.
- **A skipped week is a skipped turn.** The rotation follows the calendar, not a queue, so a game whose week falls while the repository's previous draft is still open waits a full cycle.
- **The rotation follows the list.** Adding or removing a game shifts which week each game falls on.
