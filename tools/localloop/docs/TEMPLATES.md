# Lab templates (wargames-tutorials)

In template mode the wargames task does not let the model write commands. People write the labs as templates in `tasks/wargames_tutorials/templates/*.toml`; code picks one for each page, fills in one of its options, and runs it in the practice lab before the model is asked anything. The model writes only the words around commands that are already known to work ([ADR 0005](adr/0005-template-mode.md)).

There are 29 templates with 3 options each, in five files: `shell.toml` (9), `web.toml` (8), `binary.toml` (7), `crypto.toml` (4) and `vm.toml` (1). Some serve more than one family: `encode-and-decode` serves shell and crypto pages, `audit-setuid-programs` binary and shell pages.

## The format

```toml
[[template]]
id = "find-by-attributes"                # unique: lower case, digits and dashes; it goes into the page's stamp
families = ["shell"]                     # which games' pages it may serve: shell, web, crypto, binary, vm
default = true                           # optional: offered even when no topic matches (each family needs one)
games = ["bandit"]                       # optional: only these games
skill = "Picking out files by size, type and permissions with find, instead of by name."
topics = ['\bfind\b', '\bsize\b|\bbytes\b', 'permission|executable']   # case-insensitive patterns over the page's study guide
workdir = "@dir@"                        # the folder the lab runs in, under the player's home

  [[template.option]]                    # 1 or more; 3 is the convention
  dir = "finding"
  f1 = "alpha.log"
  s1 = "120"

  [[template.step]]                      # 2 to 5
  purpose = "Make a file of exactly @s1@ bytes: printf '%0Nd' 0 writes N zeros."
  commands = '''
printf '%0@s1@d' 0 > @f1@
find . -type f -size @s1@c
'''
  allow_error = false                    # optional: true when this step is meant to end in an error

  [[template.misconception]]             # optional: a wrong statement a person's read found the model making
  step = 1                               # optional: only this step's words are checked; otherwise all of them
  pattern = '-n`?\s+(?:keeps?|preserves?)\b'   # case-insensitive, over the words
  fact = "gzip -n leaves the original file name and time out of the archive."  # sent back with the refusal
```

`@name@` is a slot. Every option must set exactly the slots the template uses, and every value must be plain text (letters, digits, space and `. _ , : / + = -`, at most 60 characters), so a value can never change what a command does. `load_templates` refuses a template that breaks any of this, before a run starts.

## Misconceptions

Some wrong statements are not caught by any general rule, because they name only things the reader can see and simply say the opposite of what happens. When a person's read finds the model making one about a template (it said `gzip -n` "preserves" the name it leaves out, twice, on two different pages), add it to the template as a misconception: a pattern for the wrong statement and the fact. Words that match are refused, and the repair request quotes the fact. Keep a pattern narrow enough that a correct sentence does not match it, and test it both ways.

## Purpose notes are facts

Each step's `purpose` is shown to the model as "what it is for", and the groundedness check treats it as something the reader can see. The words may repeat anything it says. So a purpose note must be true of the commands and of what they print, with the slots filled in; it is the one place a person vouches for the explanation. When the output depends on something the note cannot know (an address, a compiler's choice of instruction), say so in general terms or not at all.

## How a page gets its lab

1. **Rank.** For a page of family F, every template that serves F is scored: one point per topic pattern that matches the page's study guide, title or description, plus 0.1 for a default template, minus 0.75 for each other page of the same game whose stamp already names the template (so a game's tutorials vary). Templates with no matching topic are dropped unless they are a default. Ties break by a hash of page and template, so the order is stable.
2. **Plan.** The four best templates are tried in order. For each, the options are tried starting at one chosen by a hash of the page's id. An option is rejected if its commands contain the level's own names or numbers (a lab that rebuilds the level gives it away), or if it fails in the lab: the steps are run twice, in two fresh containers, and held to the same checks as invent mode (no errors, no masked errors, stable output, not too long, something printed at the end). The first option that passes is the plan, cached on the item with its real output. No model has been called yet.
3. **Words.** The model gets the page's study guide, the titles already used in the game, and for each step its purpose note, commands and real output, plus one worked example. It answers with a title, an intro, a label and explanation per step, and a closing exercise, in a schema with exactly as many steps as the plan.
4. **Check the words.** The content rules (no attack words, no suggestion to change a program through its input, no repair talk, no game hosts, accounts or the word password, no tool named when sending the reader back to the level, no lists or headings, no Liquid) and groundedness: every backticked span and every number of two or more digits in a step's words must appear in that step's commands, output or purpose note, or an earlier step's; every span in the intro must appear somewhere in the lab. Problems go back to the model with its previous answer.
5. **Review.** The same model, thinking, reads the whole tutorial with the real output and may object that it is off topic or gives the level away. Because the commands come from a template, words cannot fix that: the template is set aside for this page, the next one is planned, and the words are written afresh. Corrected words from the reviewer are used only if they pass step 4's checks.
6. **Write and replay.** The page is rendered from the plan's real output, stamped with `template=<id>`, and replayed once more by the site's own `verify-tutorials.py`.

`status` reports results by template, so a template whose words keep failing shows up.

## Adding a template

1. Pick a skill that many pages share and that can be shown by building something small and observing it. Read [SAFETY.md](SAFETY.md) first: a template is the only place commands come from, so the boundary is enforced here more than anywhere.
2. Write it with three options whose values differ in ways that change the output (sizes, names, ports), and purpose notes that are true for every option.
3. Run it: `python3 localloop.py selftest --config targets/lifehacker-wargames.toml --template <id> --show-output`. Every option must pass, and you should read the output of each against its purpose notes.
4. Check where it would be used: `--dry-run` shows the work list; a trial run file with an `only` list shows the result.
5. Run `python3 -m unittest`: the tests hold every template to the content rules and refuse attack words in purpose notes.

Web templates use ports 8081 to 8095; give a new one its own port, so two labs in one container never collide. Fix anything time-dependent: `gzip -n`, `tar --mtime=… --sort=name --owner=0 --group=0`, fixed `GIT_*_DATE`.

## The worked example

`WORDS_EXAMPLE` in the task is the example the words prompt shows: the `find-by-attributes` template's first option, the output the lab really prints for it, and an answer that passes every check. `selftest` re-runs the lab and fails if the stored output no longer matches, so the example cannot drift from the truth.
