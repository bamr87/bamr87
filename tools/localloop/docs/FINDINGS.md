# Findings

Every trial and run of the wargames task, in order, with what each one changed. All runs used Ollama on the RX 9070 XT at about 82 output tokens a second for `qwen3-8b-cc`. "Accepted" means the mechanical checks passed and the page was written; "kept" means a person read it and kept it. Numbers come from the ledgers.

## Invent mode: the model writes the whole lab (2026-12-10 to 11)

| Run | Pages | Model | Accepted | Notes |
| --- | --- | --- | --- | --- |
| Trial 1 | 6 | `qwen3-8b-cc` | 2 (after 3 and 2 attempts) | 5 min, 22 model calls |
| Trial 2 | 5 | `qwen3-8b-cc` | 2 (3 and 2 attempts) | 11 min |
| Bake-off A | 6 | `qwen3-8b-cc` | 2 (2 and 2) | 6 min; 113 s of 339 s model time was loading |
| Bake-off B | 6 | `qwen3-8b-cc`, thinking on every answer | 1 (3) | 12 min; thinking doubled the time and did not help |
| Bake-off C | 6 | `qwen2.5:14b` | 2 (3 and 3) | 32 min; 51 tokens a second, and 690 s of loading while sharing the GPU |
| Trial 3 | 10 | `qwen3-8b-cc` | 2 (2 and 5) | 15 min; a third of model time was reloads |
| Full run 1 | 46 of 216 reached | `qwen3-8b-cc` | 2 | 44 min, stopped. The commonest reason a page failed was a wrong prediction of a step's output (13 of 44), which led to dropping predictions for every step but the last ([ADR 0004](adr/0004-no-predictions.md)); 6 more ended on an answer the model could not finish |
| Trial 4 | 10 | `qwen3-8b-cc` | 1 (3) | 8 min; a check of the changes made after run 1 before restarting |
| Full run 2 | 79 of 213 reached | `qwen3-8b-cc`, 4 workers, `num_ctx` 10240 | 23 (1 on the first draft) | 62 min, 502 model calls; stopped after a boundary crossing |

What the bake-off showed: the bigger model and thinking mode cost two to five times the time for the same yield. The pinned 8B model without thinking stayed.

What full run 2 showed, after every accepted page was read under the screening protocol: **none of the 23 was kept**, and all were reverted. The commands ran, but:

- the words described something the commands did not do, or claimed a property the output contradicted (a "weak encryption" that was plain text; a random source the program did not use);
- notes about a repair leaked into the words ("the command failed because…");
- failures were hidden behind `|| true`, with the tool's error still in the output;
- steps were useless or repeated each other;
- labs were framed as attacks, and one crossed the content boundary ([SAFETY.md](SAFETY.md#the-two-incidents)).

Re-checked offline with the rules added afterwards: the tightened static checks alone reject 7 of the 23; with the lab replayed, 13, including every page that leaned toward an attack. The other 10 pass every check and are still wrong, because no mechanical check can tell a true explanation from a plausible one in general. That is the finding behind [ADR 0005](adr/0005-template-mode.md).

## The cost of sharing the GPU

Other services call the same Ollama server with other models and context sizes (the triage service runs `qwen2.5:14b` at 4,096). Each change of model or context reloads: 282 loads in three hours, 36% of the loop's model time. Asking for a fixed 10,240-token context made `qwen3-8b-cc` small enough (5.5 GiB) to stay resident beside the 14B model; loading fell to about 12% of model time in run 2 (369 s of 2,996 s).

## Template mode: people write the labs, the model writes the words (2026-12-11)

29 templates, 87 options, all replayed clean by `selftest` before the trial.

### Trial 1: 25 pages across every family

`targets/lifehacker-wargames-trial.toml`: 7 Bandit, 6 Natas, 2 Krypton, 8 pages from binary games, 1 from a VM game, 1 Semtex; `qwen3-8b-cc`, 4 workers, 5 attempts, `num_ctx` 10240.

| Measure                     | Template trial | Invent mode, full run 2 |
| --------------------------- | -------------- | ----------------------- |
| Accepted by the checks      | 20 of 25 (80%) | 23 of 79 (29%)          |
| Accepted on the first draft | 16             | 1                       |
| Attempts per accepted page  | 1.20           | 4.48                    |
| Accepted pages an hour      | 83             | 22                      |
| Model time spent generating | 66% of 14 min  | 71% of 62 min           |
| Kept after a person's read  | 12 of 20       | 0 of 23                 |

Why the five failures failed:

- Four were the checks' fault, all fixed since. Twice the model quoted a command containing `\n`: JSON decoded it into a line break, the words' whitespace was then collapsed, and the quote no longer matched the commands, so the identical answer was refused five times running. Once a step mentioned a tool that only a later step uses, and the repair message did not say so. Once a folder was written with a trailing slash.
- One was correct behaviour: on vortex5 the reviewer judged every template that fits the page off topic, so the page got no tutorial.

Why 8 of the 20 accepted pages were not kept, from reading every one after the screen passed them all:

- **Over the line in words (3).** Around benign template commands, one closing exercise suggested adding commands to a script's input (the same page also said `$HOME` "is not expanded" beside output showing it expanded); one intro promised to "trick" a program by intercepting its library calls, something the lab does not do; one closing sentence told the reader which tool to run on the level, a hint at its solution.
- **Facts inverted (2).** The purpose note said one thing and the words the opposite: `gzip -n` "preserves" the name and time it leaves out; PHP variables "are sent" to the browser in a lab that shows they are not (that page also pointed at the level's password).
- **The password, and a defect of mine (1).** The closing sentence mentioned the level's password, and my label clean-up cut `..` off "except . and ..".
- **Small inaccuracies (2).** A title that promised something the lab does not do, and a loose description of a register.

What changed after the trial:

- Escapes inside backticks survive the clean-up, and the prompt asks for short quotes, not whole command lines; a misquoted command line gets its own repair message.
- A forward reference names the step where the tool first appears; a trailing slash on a folder name counts as the folder.
- New word rules: suggestions to put commands or special characters into a program's input (`INJECTION_HINT`), the word password, attack verbs (trick, intercept, spoof, forge, bypass), and a command named in the sentence that sends the reader back to the level. The screen uses them too, and flagged one page kept from an earlier session, which was reverted unread.
- One template purpose note was reworded to describe what printf receives instead of saying the data changes the command.

Re-checked with the rules added after the trial, 5 of the 8 are refused by code, including all three that went over the line (one of them only in the words the reviewer merged, which the merge now holds to the new rules too). The 3 that still pass every check are errors of truth: an inverted fact, a misleading title, a loose description. A person's read stays mandatory: template mode moves the errors from "the lab does something else" to "a sentence says the opposite of its purpose note", which is much less to read for, but not nothing.

### Trials 2 and 3: the pages that were left

Each trial ran only the sample's pages that still had no kept tutorial, after the fixes the previous one prompted, with its own ledger (`targets/lifehacker-wargames-trial2.toml`, `-trial3.toml`). These are the hardest pages of the sample by selection.

|  | Trial 2 | Trial 3 |
| --- | --- | --- |
| Pages | 14 (13 left from trial 1, and natas4, reverted by the screen) | 10 |
| Accepted by the checks | 5 | 6 |
| Kept after a person's read | 4 | 4 |
| Loop time | 7 min | 7 min |

- **Trial 2.** The new word rules refused most of the failures, which was the point: the model kept writing "password" or naming a tool in the sentence that sends the reader back to the level, and one page's words tripped the injection-hint rule. The rest were a step naming a tool its next step uses, and a command quote missing a `\n`. The `gzip -n` page came back with the same inverted fact, so a stronger prompt was not going to fix it.
- **Fixes after trial 2.** Template misconceptions: a template lists a wrong statement a person found the model making, with the fact, and words that match are refused ([TEMPLATES.md](TEMPLATES.md#misconceptions)). Code now drops a closing sentence that says "password" or names a tool for the level, and the standard sentence takes its place; replaces a near-miss command quote with the real line; and lets a step name a tool that a later step's commands use (values and numbers must still have been shown).
- **Trial 3.** The `gzip -n` page came back correct. Of the two not kept, one said a single `printf` "runs as three separate commands", and one called `ltrace` a tracer of system calls and had a quote cut off by a double quote ending the JSON string. All three became checks: two misconceptions, and a refusal of any field with an unclosed backtick.

### Where the sample stands

19 of the 25 sample pages now have a tutorial a person has read and kept; 6 have none yet (bandit1, bandit14, natas3, natas9, leviathan1, semtex2), refused by the rules rather than written wrong. With natas4, regenerated in trial 2, and the 3 loop pages and 2 hand-written ones kept from before, the worktree holds 25 tutorials. Every one replays clean with the site's `verify-tutorials.py`, passes the prose lint, changes nothing outside its study guide, and passes the screen. They are uncommitted.

Small imprecisions remain in some kept pages, the kind an editor would tighten rather than a reader be misled by: "`gcc -g` … making symbols visible" (`nm` lists the functions without `-g` too), a title that puts `grep` first in a lab mostly about `sort` and `uniq`, a closing exercise that suggests a tool the lab does not have.

### What the three trials say about a full run

- Throughput is not the constraint: the first trial worked through 25 pages in 14 minutes, so the 194 pages still without a tutorial would take about two hours of loop time, at 40 to 85 accepted pages an hour.
- The person's read is the constraint, and it is not optional. Of 31 pages accepted over three trials, 20 were kept; of the 11 not kept, 3 went over the line in words, 7 stated something false, and 1 mentioned the level's password. Every one of those now has a rule, but the next run will find new ones. With the screen run first, reading takes a few minutes a page.
- Run it in batches of one or two games, read each batch, turn each catch into a rule, and only then start the next.
