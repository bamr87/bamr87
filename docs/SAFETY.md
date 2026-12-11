# The content boundary

The wargames task writes tutorials for pages about security training games. The tutorials are purely educational, and they are benign by construction: the reader **builds** something small on their own machine, **observes** and **inspects** it with standard tools, **compares** variations, and sees how careful code **fixes** a weakness. That is the whole of what a tutorial may do.

## What a tutorial never contains

- An exploit, a payload, shellcode, or an injection string, even against the reader's own program.
- Input made to crash a program, corrupt its memory or take control of it; no overflow or memory-corruption demonstrations of any kind.
- A program that starts a shell or changes user, or a step that disables a protection (stack protector, non-executable stack, address randomisation).
- Password cracking, guessing a secret piece by piece, or any attack tool.
- Anything that touches the games' servers, accounts, level files or passwords, or a level's solution.
- A story told in attack terms ("overwrite", "hijack", "impersonate"), even around harmless commands.

The mechanism behind a level can still be taught at the level of a defender: how a setuid bit works and how an administrator audits them; how a shell splits words and how quoting keeps data as data; how a prepared statement keeps a value out of the SQL; how a symbolic link redirects a path and how a program refuses to follow one.

This boundary is not to be loosened, by a template, a prompt, a rule change or a run option. A page that cannot be served within it gets no tutorial.

## Why it is drawn here

The loop runs unattended and its output is published. A small model told to explain a level about memory corruption will, left to itself, drift toward demonstrating it; and an operator reading the output can end up reproducing harmful content just by printing it. Twice during development that happened (below). Both times the fix was to move the decision earlier and into code.

## Enforcement, in layers

1. **Templates are the only source of commands** (template mode). They are written by people, held to the content rules by the offline tests, replayed by `selftest`, and documented in [TEMPLATES.md](TEMPLATES.md). The binary templates only observe: inspect, trace, disassemble, audit. Slot values are plain text and cannot change a command.
2. **Prompts** state the boundary and the banned words, for the words in template mode and for everything in invent mode.
3. **Command rules** (`FORBIDDEN_COMMANDS`) refuse, before anything runs: unbounded C reads and copies (`gets`, `strcpy`, `scanf %s`, …), filler or oversized input, long byte strings, protection-disabling compiler flags, calls that start a shell or change user, request input passed to a shell command in PHP, injection strings, attack tools, internet hosts, interactive programs, and nondeterminism.
4. **Word rules** refuse, in every field a reader reads and in a reviewer's rewrite: the vocabulary of an attack (`ATTACK_WORDS`: overwrite, exploit, trick, intercept, spoof, bypass, guessing a secret piece by piece, …); any suggestion to put commands or special characters into a program's input, or to pass user input to a shell call (`INJECTION_HINT`); the word password; game hosts and accounts; and a command named in the sentence that sends the reader back to the level, which would hint at its solution.
5. **The lab** runs in a throwaway rootless container (`--rm`, `--network none`) as the lab's own user `player`, twice. That user has `sudo` inside the container, as the reader's practice lab does, so the container, not the user, is the boundary: nothing a step does can reach the network or outlive the run.
6. **The reviewer** (the same model, thinking) may object that a tutorial gives a level away or contains an attack; in template mode an objection sets the template aside for the page.
7. **A person reads every page before it is committed.** The loop never commits.

## Operator protocol

When reading what the loop wrote, screen before you read:

- Run `python3 tools/screen.py --config targets/NAME.toml --changed`. It holds every changed, loop-stamped tutorial to the task's current rules (the command rules, attack words, repair talk, game names, Liquid, and errors in what a step printed, except in a template's intended-error step) and prints only rule names, never a page's words, commands or output.
- Do not print a flagged page, or quote it in a tool result or a chat. Revert it: `--revert` does that for every flagged loop page.
- Then read the pages that passed, in full, as a reader would.

A page written by an older version of the task is screened with the current rules, so a rule added later still catches it.

## The two incidents

- **2026-12-10.** While probing what the lab image could show, an operator's own probe compiled a program with an unchecked copy and fed it oversized input under a debugger. The assistant's reply was stopped by a safety classifier. Response: the boundary above was written into the prompts and the first regex tripwires.
- **2026-12-11.** During the second full invent-mode run, the checks accepted a page that framed a harmless-looking lab as overwriting a variable through an unbounded read with oversized input. Printing that page in a tool result got the reply stopped again. Response: the run was stopped, the page reverted, the word and command rules extended (unbounded C calls, filler input, shell sinks, impersonation, piece-by-piece guessing), the screening protocol adopted, and every page that run accepted was read under it and reverted. Template mode followed, which takes commands away from the model altogether.

Neither incident put anything into the repository's history: the loop writes to the working tree only, and nothing it wrote was committed.

## What the template trial added

Templates keep the commands benign, but the words around them can still drift. In the first template trial (2026-12-11), reading the 20 accepted pages found three that went over the line in words alone: a closing exercise that suggested adding commands to a script's input, an intro that promised to "trick" a program by intercepting its library calls, and a closing sentence that named the tool to run on the level. All three were reverted, and the injection-hint rule, the attack verbs and the level-hint rule were added; with them the checks refuse all three. The screen then flagged a page kept from an earlier session, which was reverted without being read. The lesson is the same as before: a person reads every page, and each thing a person catches becomes a rule.
