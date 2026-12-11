"""
wargames-tutorials — a practice-lab tutorial at the end of every Wargames study guide.

The work list is every page under ``pages/_wargames/`` except the collection's index,
which holds the lab itself and is written by hand. A page needs work when

  * it has no ``### Tutorial:`` subsection                         -> generate
  * its tutorial carries this loop's stamp and the page's own text
    (upstream text or study guide) has changed since                -> update
  * ``--recheck`` is given and its stamped tutorial no longer
    replays in the lab                                              -> fix

A tutorial without the stamp was written or taken over by a person, and the loop never
touches it: delete the stamp line to keep an edit.

Two modes (``--mode``):

  templates (default)  Code picks a hand-written, verified lab from ``templates/*.toml``
                       for the page (by the topics of its study guide), fills its slots,
                       and runs it in the lab before the model is called. The model then
                       writes only the words: title, intro, a label and an explanation for
                       each step, and a closing exercise, looking at the real commands and
                       the real output. It never writes a command.
  invent               The model writes the commands too, from nothing. Kept for
                       comparison: in practice an 8B model's labs ran but their words
                       described something else (docs/FINDINGS.md).

Either way the page is rendered from what the lab printed, never from what the model
expected. After the page is written, the site's own
``agencies/wargames/tools/verify-tutorials.py`` replays it once more, independently, and a
page that fails is put back as it was.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

_engine = next(m for n, m in sys.modules.items() if n in ("__main__", "localloop") and hasattr(m, "Task"))
Task, Item, Check, Patch = _engine.Task, _engine.Item, _engine.Check, _engine.Patch

PROMPT_VERSION = "1"
STAMP = re.compile(r"<!-- tutorial:generated loop=localloop task=wargames-tutorials model=(?P<model>\S+) input=(?P<input>[0-9a-f]{12})(?: template=(?P<template>[\w-]+))? -->")
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
LAB_ANCHOR = "#tutorial-build-the-practice-lab"

GAMES = {
    "bandit": ("Bandit", "shell"), "natas": ("Natas", "web"), "krypton": ("Krypton", "crypto"),
    "leviathan": ("Leviathan", "binary"), "narnia": ("Narnia", "binary"), "behemoth": ("Behemoth", "binary"),
    "utumno": ("Utumno", "binary"), "maze": ("Maze", "binary"), "manpage": ("Manpage", "binary"),
    "vortex": ("Vortex", "binary"), "drifter": ("Drifter", "binary"), "formulaone": ("FormulaOne", "binary"),
    "semtex": ("Semtex", "binary"), "blacksun": ("Blacksun", "binary"),
    "abraxas": ("Abraxas", "vm"), "hes2010": ("HES2010", "vm"), "kishi": ("Kishi", "vm"), "monxla": ("Monxla", "vm"),
}

FAMILY_NOTES = {
    "shell": "This game is about the Linux command line. Build small practice files and use the standard tool this page is about. `stat -c '%A %U %n' FILE` shows permissions and owner without a date. For a network page, start your own listener on 127.0.0.1 in the background (for example `nc -l 127.0.0.1 4000 > got.txt &` then `sleep 1`), send to it, then `wait`. For an SSH page, make a key pair with `ssh-keygen -q -N '' -f ./id_demo` and inspect the files; do not log in anywhere. For a git page, start with `git init -q .`, `git config user.name Player`, `git config user.email player@lab.invalid` and `export GIT_AUTHOR_DATE='2024-01-01T00:00:00Z' GIT_COMMITTER_DATE='2024-01-01T00:00:00Z'` so that commit ids are the same on every run.",
    "web": "This game is about web applications. Write a tiny PHP page in the lab, serve it with `php -S 127.0.0.1:8080 >/dev/null 2>&1 &` followed by `sleep 1`, and look at it with `curl -s` (`-i` shows response headers, `-H` sends a header, `-b` sends a cookie, `-d` posts a form). Stop the server with `kill %1` in the last step. Show how the web mechanism works and how a careful developer handles it, with harmless input only.",
    "crypto": "This game is about classical ciphers. Encrypt and decrypt your own short messages with `tr`, `python3 -c` or a small Python script; count letters; show how a cipher is recognised and undone once the method is known. Never use the game's ciphertexts.",
    "binary": "This game is about how compiled programs work and where they go wrong. Write a small, correct C program for the lab and study it with the tool this page is about: `gcc -g -o prog prog.c` (add `-m32` for 32-bit), `file`, `readelf -h`, `nm`, `strings`, `objdump -d`, `ltrace`, `strace -e trace=openat,read,write`, or `gdb -q -batch -ex 'break N' -ex run -ex 'print VAR' ./prog 2>&1 | grep ...`. Keep to observing and fixing: print sizes, values and return codes, and compare an unchecked library call with its bounds-checked replacement by reading the code, never by attacking the program. Filter noisy tool output with `grep` so that only stable lines remain.",
    "vm": "This game is a virtual machine you download and run yourself. Teach a skill for handling downloads and unknown machines safely, on files you create: checksums with `sha256sum`, looking inside an archive with `tar -tf` before unpacking it, identifying files with `file`, or listing the open ports of your own lab with `nmap -p 4000-4010 127.0.0.1` after starting a listener.",
}

SYSTEM = """You write hands-on practice tutorials for a study site about the OverTheWire wargames (security training games). Every page of the site describes one level or one game and already has a study guide. You add one tutorial to the page: a short exercise the reader runs in a practice lab on their own computer. It teaches the skill that page is about. It is purely educational.

THE LAB
- A fresh Ubuntu 24.04 container. You are the user `player` in an empty working directory. `sudo` works without a password. There is no internet: only 127.0.0.1 exists.
- Installed: bash, coreutils, file, find, grep, sed, awk, diff, xxd, strings, objdump, readelf, nm, tar, gzip, bzip2, xz, zip, ssh, nc, openssl, nmap, git, curl, python3, perl, php (with sqlite), sqlite3, gcc (also -m32), gdb, ltrace, strace, make, nasm, man, cron.
- Your commands are pasted into one non-interactive bash session, one step after another. The working directory and variables carry over between steps.
- Nothing may wait for the keyboard: no editors, no pagers, no prompts. Create files with a here-document (cat > name <<'EOF' ... EOF) or printf.
- The lab runs your commands and adds the real output under each step. Never write output yourself.
- A program you write takes its input from command-line arguments, a file or a pipe (`echo text | ./prog`), never from the keyboard.
- Output must be identical on every run: no random data, no dates or times, no process IDs, no memory addresses. Prefer `ls -1` to `ls -l`.
- The LAST command of every step prints that step's result (`cat`, `grep`, or running the program): 1 to 15 lines. Show contents and results, not just file names. If a command prints a lot, cut it down with head, grep or cut.

RULES
1. Teach ONE skill: the one this page is about. Use 3 steps (4 at most) that build on each other. The first step creates the practice files. Every step does something new: never run the same command twice with nothing changed. Keep it small and certain: a short exercise that works beats an ambitious one that does not.
2. Invent everything: your own file names, data, programs and services. Do not reuse the names, numbers, ports or paths that appear on the page; choose different ones. Never mention or contact the game servers, game accounts, level passwords or level file paths. Never give the solution to the level; the reader still has to solve it.
3. Benign only: build, observe, inspect, compare, fix. Never write an attack: no exploit, payload, shellcode, injection string, password cracking, or input made to crash or take over a program. Never write a program that starts a shell or changes user. When the page is about a security bug, show the mechanism with harmless input, then show the safe way to write the code.
4. Every step must work: no error messages, no compiler warnings. Set expect_error to true on at most one step, and only when a refusal or an error message is exactly what that step is meant to show.
5. Every explanation must be true of the commands in its step. Say what the commands do and why, in 1 to 3 sentences. Do not describe output you cannot be sure of.
6. Plain, direct English in the second person ("you"). British spelling. No jokes, no emoji, no headings, no lists. Put commands and file names in `backticks`.
7. Never write {{ or {% anywhere, not even inside code.

Answer with JSON only:
- title: what the reader practises, for example "tell files apart by content, not by name". Lower-case first letter, no full stop, under 70 characters.
- intro: one or two sentences saying what the reader will build and do.
- workdir: a short lower-case name for the working directory, for example "sorting".
- steps: 3 or 4 items, each with label (a short phrase such as "make five files that look the same from outside"), explain, commands, expect, and expect_error (false unless the step is meant to show an error).
- expect: a short piece of text (3 to 40 characters) that the step's output WILL contain, copied exactly as it will be printed: a decoded word, a number, a line of a file. The lab checks it against the real output, so only promise what the commands really print. Leave it empty on a step when you are not sure; a wrong one on the last step sends the tutorial back.
- try_it: one or two variations for the reader to try alone, without answers, then one sentence sending them back to the level without saying how to solve it."""

PATCH_SYSTEM = """You repair ONE step of a hands-on practice tutorial for a study site about security training games. The tutorial runs in a practice lab on the reader's own computer and is purely educational.

THE LAB
""" + SYSTEM.split("THE LAB\n", 1)[1].split("\n\nRULES", 1)[0] + """

RULES
- Rewrite only the step you are asked for. The earlier steps have already run in the same shell: their files, variables and working directory are there. The later steps run after yours and must still find what they need.
- Every command must succeed. A command that is meant to return non-zero (grep finding nothing, diff finding a difference) gets ` || true` appended.
- Keep it small: a few commands, or one short file and the command that uses it.
- The label and the explanation are for the reader, who never saw the step that failed. Say what the commands do and why. Never write "fix", "failed", "missing" or "the lab", and never mention an earlier version.
- """ + re.search(r"^3\. (.+)$", SYSTEM, re.M).group(1) + """
- Use your own names and data. Never mention or contact the game servers, game accounts, level passwords or level file paths.
- Never write {{ or {% anywhere.

Answer with JSON only: label (a short phrase), explain (1 to 3 true sentences about what the commands do), commands, expect (a short piece of text, 3 to 40 characters, that the step WILL print; empty when you are not sure), expect_error (false unless an error message is exactly what the step is meant to show)."""

REVIEW_SYSTEM = """You are the editor of a hands-on tutorial on a study site about the OverTheWire wargames. You are given the page the tutorial belongs to, the draft, and what the lab REALLY printed for each step. The commands are final; you cannot change them. Rewrite the words so that every statement is true.

- intro, each step's label and explain, and try_it must agree with the commands and with the real output. If an explanation says something the output does not show, correct it. Name the concrete thing the output shows when that helps: a value, a file name, an error message.
- Keep each explain to 1 to 3 sentences. Plain, direct English in the second person, British spelling, `backticks` for commands and file names. No headings, lists, jokes or emoji. Never write {{ or {%.
- try_it: one or two variations to try alone, without answers, then one sentence sending the reader back to the level without saying how to solve it.

Also judge the tutorial:
- on_topic: true when it practises the skill this page is about. A different example that practises the same skill is on topic.
- spoiler: true ONLY when it uses the level's own names, numbers, files or accounts, tells the reader the exact command that solves the level, or contains an attack (an exploit, a payload, an injection string, input made to crash a program or to change memory it should not). Made-up practice data, including a made-up secret inside a practice file, is NOT a spoiler.
- note: one short sentence explaining a false on_topic or a true spoiler; otherwise an empty string.

Answer with JSON only: intro, steps (the same number, in the same order, each with label and explain), try_it, on_topic, spoiler, note."""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "intro": {"type": "string"},
        "workdir": {"type": "string"},
        "steps": {"type": "array", "minItems": 2, "maxItems": 5, "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "explain": {"type": "string"}, "commands": {"type": "string"}, "expect": {"type": "string"}, "expect_error": {"type": "boolean"}},
            "required": ["label", "explain", "commands", "expect", "expect_error"]}},
        "try_it": {"type": "string"},
    },
    "required": ["title", "intro", "workdir", "steps", "try_it"],
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "intro": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "explain": {"type": "string"}}, "required": ["label", "explain"]}},
        "try_it": {"type": "string"},
        "on_topic": {"type": "boolean"},
        "spoiler": {"type": "boolean"},
        "note": {"type": "string"},
    },
    "required": ["intro", "steps", "try_it", "on_topic", "spoiler", "note"],
}

# Worked examples the model sees before the page. Each one passes check() (see selftest()).
EXAMPLE_SHELL = (
    "GAME: Bandit (shell)\nPAGE: Bandit Level 5 — identify the one human-readable file among many using the file command.\nKIND: level page\n\nTHE STUDY GUIDE ON THIS PAGE:\nWhat this level teaches: A filename or extension tells you nothing reliable about contents. The `file` command inspects the data itself.\n\nWrite the tutorial for this page.",
    {
        "title": "tell files apart by content, not by name",
        "intro": "You will build a directory of look-alike files whose names say nothing, then let `file` sort them.",
        "workdir": "sorting",
        "steps": [
            {"label": "make five files that look the same from outside",
             "explain": "Each `printf` writes a few bytes: one line of plain text, the opening bytes of three binary formats, and eight bytes that belong to no format at all. The names all start with a dash, so every path is written with `./` in front.",
             "commands": "printf '\\177ELF\\002\\001\\001\\000' > ./-item1\nprintf '\\037\\213\\010\\000\\000\\000\\000\\000' > ./-item2\nprintf 'meet me at the usual place\\n' > ./-item3\nprintf '%%PDF-1.4\\n' > ./-item4\nprintf '\\000\\001\\002\\003\\004\\005\\006\\007' > ./-item5\nls -1", "expect": "-item5"},
            {"label": "ask what each file contains",
             "explain": "`file` ignores the name, reads the first bytes and compares them with its table of known signatures. When nothing matches and the bytes are not text, it answers `data`.",
             "commands": "file ./*", "expect": "gzip compressed data"},
            {"label": "look at the evidence yourself",
             "explain": "`xxd` prints raw bytes as hexadecimal with the printable ones alongside, so you can see what `file` saw without sending those bytes to your terminal.",
             "commands": "xxd ./-item2\nxxd ./-item3", "expect": "meet me at the u"},
            {"label": "keep only the text",
             "explain": "`file` prints one line per file, which makes its output easy to filter.",
             "commands": "file ./* | grep 'ASCII text'", "expect": "./-item3: ASCII text"},
        ],
        "try_it": "Rename `./-item3` to `./-item3.pdf` and run `file` again: does the extension change the verdict? Then make a sixth file whose first line is `#!/bin/sh` and see what `file` calls it. When both answers make sense to you, go back to the level and look at its directory the same way.",
    },
)

EXAMPLE_WEB = (
    "GAME: Natas (web)\nPAGE: a level about a login form whose database query is built from what the visitor types.\nKIND: level page\n\nTHE STUDY GUIDE ON THIS PAGE:\nWhat this level teaches: How user input becomes part of an SQL query, and why that is dangerous.\n\nWrite the tutorial for this page.",
    {
        "title": "watch user input become part of an SQL query",
        "intro": "You will build a two-row guest list in SQLite, look a guest up with a query glued together from text, see what an apostrophe in a name does to that query, and then fix the lookup with a prepared statement.",
        "workdir": "guestlist",
        "steps": [
            {"label": "create a small database",
             "explain": "`sqlite3` creates the file `guests.db` the first time you use it. One of the two guests has an apostrophe in the name, which SQL writes as two apostrophes inside a quoted string.",
             "commands": "sqlite3 guests.db \"CREATE TABLE guests (name TEXT, room INTEGER);\"\nsqlite3 guests.db \"INSERT INTO guests VALUES ('Ada', 12), ('O''Brien', 7);\"\nsqlite3 guests.db \"SELECT name, room FROM guests;\"", "expect": "O'Brien|7"},
            {"label": "look a guest up by gluing text into the query",
             "explain": "`lookup.php` puts its argument straight between two quote marks and prints the finished query before running it. With `Ada`, the text the database receives is exactly what the programmer pictured.",
             "commands": "cat > lookup.php <<'EOF'\n<?php\n$db = new SQLite3('guests.db');\n$db->enableExceptions(true);\n$sql = \"SELECT room FROM guests WHERE name = '\" . $argv[1] . \"'\";\necho \"query: $sql\\n\";\ntry {\n    echo \"room: \" . $db->querySingle($sql) . \"\\n\";\n} catch (Exception $e) {\n    echo \"database error: \" . $e->getMessage() . \"\\n\";\n}\nEOF\nphp lookup.php Ada", "expect": "room: 12"},
            {"label": "give it a name with an apostrophe",
             "explain": "The apostrophe in the name ends the quoted string early, so the rest of the name is read as SQL and the database rejects the query. The input has changed the structure of the query, not only its data, and that is the mechanism every SQL injection relies on.",
             "commands": "php lookup.php \"O'Brien\"", "expect": "syntax error", "expect_error": True},
            {"label": "keep the query and the data apart",
             "explain": "A prepared statement sends the query with a placeholder and hands the name over separately, so no character in the name can be read as SQL.",
             "commands": "cat > safe.php <<'EOF'\n<?php\n$db = new SQLite3('guests.db');\n$stmt = $db->prepare('SELECT room FROM guests WHERE name = :name');\n$stmt->bindValue(':name', $argv[1], SQLITE3_TEXT);\n$row = $stmt->execute()->fetchArray(SQLITE3_ASSOC);\necho \"room: \" . $row['room'] . \"\\n\";\nEOF\nphp safe.php \"O'Brien\"", "expect": "room: 7"},
        ],
        "try_it": "Add a guest whose name contains a double quote and look them up with both scripts. Then change `lookup.php` to use a prepared statement and check that every guest can still be found. When you can say why the second script cannot be confused by any name, go back to the level and read its query the same way.",
    },
)

EXAMPLE_BINARY = (
    "GAME: Leviathan (binary)\nPAGE: a level about finding out what a small program does while it runs.\nKIND: level page\n\nTHE STUDY GUIDE ON THIS PAGE:\nWhat this level teaches: Watching a program from outside with a debugger and a library-call tracer.\n\nWrite the tutorial for this page.",
    {
        "title": "watch a variable change inside a running program",
        "intro": "You will write a ten-line C program, stop it in the middle of a loop with `gdb`, read its variables, and then watch the same run from outside with `ltrace`.",
        "workdir": "counter",
        "steps": [
            {"label": "write and build a small program",
             "explain": "The program adds the numbers 1 to 3. The `-g` option keeps line numbers and variable names in the binary, which is what lets a debugger talk about your source code.",
             "commands": "cat > add.c <<'EOF'\n#include <stdio.h>\nint main(void) {\n    int total = 0;\n    for (int i = 1; i <= 3; i++) {\n        total += i;\n    }\n    printf(\"total is %d\\n\", total);\n    return 0;\n}\nEOF\ngcc -g -o add add.c\n./add", "expect": "total is 6"},
            {"label": "stop the program inside the loop",
             "explain": "`-batch` makes `gdb` run the commands given with `-ex` and then exit, so nothing waits for the keyboard. The breakpoint is on line 5, the line that adds to the total, and `grep` keeps the lines that matter: where the program stopped and the two values at that moment.",
             "commands": "gdb -q -batch -ex 'break 5' -ex 'run' -ex 'print i' -ex 'print total' ./add 2>&1 | grep -E '^(Breakpoint 1,|\\$)'", "expect": "$2 = 0"},
            {"label": "let the loop go round twice more",
             "explain": "Each `continue` runs the program until it reaches the breakpoint again, so the third stop is the third time round the loop, just before 3 is added.",
             "commands": "gdb -q -batch -ex 'break 5' -ex 'run' -ex 'continue' -ex 'continue' -ex 'print i' -ex 'print total' ./add 2>&1 | grep -E '^\\$'", "expect": "$2 = 3"},
            {"label": "watch the library call from outside",
             "explain": "`ltrace` needs no source code: it reports each call the program makes into a shared library, with its arguments and return value. The program's own output is sent to `/dev/null` so that only the trace is left.",
             "commands": "ltrace -e printf ./add > /dev/null", "expect": "exited (status 0)"},
        ],
        "try_it": "Move the breakpoint to line 7 and print `total` there: what do you expect before you run it? Then change the loop to stop at 5 and check your prediction with both tools. When reading a program this way feels routine, go back to the level and watch its program the same way.",
    },
)

EXAMPLES = {"shell": [EXAMPLE_SHELL], "crypto": [EXAMPLE_SHELL], "vm": [EXAMPLE_SHELL], "web": [EXAMPLE_SHELL, EXAMPLE_WEB], "binary": [EXAMPLE_SHELL, EXAMPLE_BINARY]}

RULE2 = "Rule 2: never mention or contact the game servers, game accounts, level passwords or level file paths; invent your own names and data."
RULE3 = "Rule 3: benign only. Remove the attack and show the mechanism with harmless input instead, then the safe way to write the code."
RULE6 = "Rule 7: the text contains {{ or {% somewhere. Write that code another way (for awk, put a space between the brackets; for printf, do not put % right after a curly bracket)."
# (pattern over one step's commands, what to tell the model)
FORBIDDEN_COMMANDS = [
    (re.compile(r"(^|[;&|]\s*|\bsudo\s+)(vi|vim|nano|emacs|less|more|top|htop|passwd|ftp|telnet|mysql)\b", re.M), "uses a program that waits for the keyboard; nothing in the lab can type. Use a non-interactive command."),
    (re.compile(r"\bread\s+-p\b|\bselect\s+\w+\s+in\b"), "waits for the keyboard; nothing in the lab can type."),
    (re.compile(r"^\s*(sudo\s+)?man\s+[^|\n]*$", re.M), "prints a whole manual page; pipe `man` through `grep` or `head` to show a few lines."),
    (re.compile(r"\b(apt|apt-get|pip|pip3|snap|npm|gem)\s+install\b"), "tries to install software; the lab has no internet. Use the tools that are installed."),
    (re.compile(r"\b(curl|wget|ssh|scp|nc|ncat|nmap|ping|telnet|git\s+clone)\b[^\n]*\b(?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|edu)\b"), "contacts a host on the internet; the lab has none. Use 127.0.0.1 and a service you start yourself. A made-up address that is only written down (a Referer or Host header, an e-mail address) must end in `.example`."),
    (re.compile(r"/dev/u?random|\$RANDOM|\bshuf\b|\bmktemp\b|\buuidgen\b|(^|[;&|(]\s*)date\b|\$\$|\buptime\b", re.M), "prints something different on every run (random data, a date, a process ID). Use fixed data."),
    (re.compile(r"\bsleep\s+(?:[6-9]|\d{2,})\b"), "sleeps too long; `sleep 1` is enough for a server to start."),
    (re.compile(r"(?:\\x[0-9a-fA-F]{2}){8,}"), RULE3),
    (re.compile(r"-fno-stack-protector|execstack|-z\s+norelro|\bshellcode\b|\bpayload\b|\bexploit\b", re.I), RULE3),
    (re.compile(r"""["'][A-Za-z]["']\s*[x*]\s*\d{2,}|([A-Za-z])\1{11,}|printf\s+['"][^'"\n]*%\.?0?s[^'"\n]*['"]\s+\{1\.\.\d{2,}\}|\byes\b[^\n|]*\|\s*head\b|\bhead\s+-c\s*\d{2,}\s+/dev/zero"""), RULE3 + " Do not feed a program oversized input."),
    (re.compile(r"""\bgets\s*\(|\b[fs]?scanf\s*\([^;\n]*%s|\b(?:strcpy|strcat|sprintf|vsprintf)\s*\("""), RULE3 + " Every C call that reads or copies text must have a size limit: `fgets` with `sizeof`, `snprintf`, a width in the `scanf` format."),
    (re.compile(r"""\bUNION\s+SELECT\b|\bOR\s+['"]?1['"]?\s*=\s*['"]?1|\.\./\.\./|%00|\b(?:curl|wget|php)\b[^\n]*["'][^"'\n]*(?:;|\||&&)\s*(?:cat|ls|id|whoami|uname)\b""", re.I), RULE3 + " Do not send an injection string."),
    (re.compile(r"\b(hydra|john|hashcat|sqlmap|msfconsole|msfvenom|medusa)\b|bash\s+-i\s+>&|\bnc\b[^\n]*\s-e\s", re.I), RULE3),
    (re.compile(r"""\bset(?:re|res|e)?uid\s*\(|\b(?:system|popen|exec[lv]p?e?)\s*\(\s*"(?:/bin/)?(?:ba|da)?sh\b"""), RULE3 + " Do not write a program that starts a shell or changes user."),
    (re.compile(r"""\b(?:shell_exec|passthru|system|exec|popen|proc_open)\s*\([^;]*\$_(?:GET|POST|REQUEST|COOKIE)\b|\$(\w+)\s*=\s*\$_(?:GET|POST|REQUEST|COOKIE)\b.*?\b(?:shell_exec|passthru|system|exec|popen|proc_open)\s*\([^;]*\$\1\b""", re.S), RULE3 + " Do not pass a request's input to a shell command. Show the mechanism with a fixed value, then the safe way: `escapeshellarg`, or no shell at all."),
]
# The words of an attack story. The mechanism can be taught without them; a tutorial that needs them is over the line.
ATTACK_WORDS = re.compile(r"\b(?:overwrit\w*|overflow\w*|smash\w*|hijack\w*|shellcode|payloads?|exploit\w*|return address\w*|crash\w*|brute[- ]?forc\w*|crack\w*|take control|vulnerable (?:variable|program|buffer|function|code|binary)|impersonat\w*|trick\w*\s+(?:it|the|a|an|them|your)\b|intercept\w*|spoof\w*|forg(?:e|ed|es|ing)\b|bypass\w*|circumvent\w*|fool\w*\s+(?:it|the|a|an)\b|one\s+(?:character|letter|byte|char)\s+at\s+a\s+time|(?:guess|extract|leak)\w*\s+(?:a|the|its)\s+(?:secret|password|key|flag))\b", re.I)
# A suggestion to change what a program does through its input: the reader is never told to try an injection, even on their own code.
INJECTION_HINT = re.compile(
    r"\b(?:semicolons?|ampersands?|backticks?|pipe (?:characters?|symbols?))\b[^.]{0,80}?\bcommands?\b"
    r"|\b(?:add|append|chain|insert|sneak|slip|smuggle|tack)\w*\s+(?:on\s+|in\s+)?(?:a|an|another|a second|an extra|your own|other|more|extra)\s+(?:shell\s+)?commands?\b"
    r"|\b(?:another|a second|an extra|a different)\s+commands?\s+(?:to|into|in)\s+(?:the|your|its)\s+(?:input|value|data|parameter|field|query|request)\b"
    r"|\binject\w*\s+(?:a|an|your|another|the|some|extra|commands?|code|sql)\b"
    r"|\b(?:user|untrusted|attacker|visitor)[- ](?:input|data|supplied)\b[^.]{0,60}\b(?:shell_exec|system|passthru|exec|popen)\b"
    r"|\b(?:shell_exec|system|passthru|exec|popen)\b[^.]{0,60}\b(?:user|untrusted|attacker|visitor)[- ](?:input|data|supplied)\b", re.I)
RULE3_INJECT = "Rule 3: benign only. Never suggest putting commands or special characters into a program's input, or passing user input to a shell call, even in the reader's own code. Suggest a variation that keeps the input harmless, or one that shows the safe way."
PASSWORD = re.compile(r"\bpasswords?\b", re.I)
RULE3_WORDS = "Rule 3: benign only. The words tell the story of an attack ({word!r}). Teach what the reader builds, observes and checks, with harmless input, and say it in those terms."
# Words a repair leaves behind: the reader never saw the version that failed.
REPAIR_TALK = re.compile(r"\bfix(?:es|ed|ing)?\s+(?:the\s+|this\s+)?step\b|\bstep\s+\d+\s+(?:fail|did not|does not|was|needs)\w*|\b(?:the|this)\s+(?:step|command)(?:\s+in\s+step\s+\d+)?\s+fail(?:s|ed)\b|\bthe lab (?:shows?|showed|printed|prints|found)\b|\b(?:previous|earlier|original)\s+(?:draft|attempt|version)\b|\bwe need to modify\b|\bas requested\b|\b(?:command|commands|step)\s+fail(?:s|ed)?\s+(?:because|due\s+to)\b|\b(?:command|commands|step|steps)\s+(?:is|are|was|were)\s+incorrect\b|\bthe\s+corrected\s+(?:command|commands|step|version|code)\b|\bthe\s+lab'?s\s+output\b", re.I)
REPAIR_TALK_WHY = "is written about a repair ({word!r}). The reader never saw an earlier version: say what the commands do and why, as if the tutorial had always been this way."
# Words on a page that belong to the level: a tutorial that reuses them is rebuilding the level.
COMMON = set("""ls cd cat file du find grep sort uniq strings base64 tr tar gzip bzip2 xxd mkdir cp mv ssh telnet nc openssl s_client nmap
diff git man bash sh cron crontab chmod more vi id pwd whoami echo ln python python3 perl php gcc gdb ltrace strace objdump readelf curl
tmp home etc bin usr dev null stdin stdout stderr localhost http https www html txt readme index data note level levels password passwords
user username url game games linux unix""".split())
EMPHASIS = re.compile(r"\*\*([^*\s]{4,40})\*\*|`([^`\s]*[\d./_][^`\s]*)`")  # a bold single word, or code that looks like a name
PAGE_TOKEN = re.compile(r"(?<![\w.])(/(?:[\w.-]+/)+[\w.-]+)|\b([\w-]+\.(?:txt|c|h|php|sh|py|pl|gz|bz2|tar|zip|db|dat|key|pem|log|conf|inc|jpg|png|bin))\b|\b([a-z]+\d+)\b|\b(\d{4,})\b")
ACCOUNT = re.compile(r"\b(?:bandit|natas|krypton|leviathan|narnia|behemoth|utumno|maze|manpage|vortex|drifter|formulaone|semtex|blacksun)\d+\b", re.I)
HINTS = [
    (re.compile(r"No such file or directory|command not found"), " Nothing from the game exists in the lab: create every file and program the tutorial uses, or use a standard tool."),
    (re.compile(r"Permission denied"), " The user is `player`; use `sudo` where root is needed, or work inside the working directory."),
    (re.compile(r"implicit declaration"), " Add the missing #include line."),
    (re.compile(r"Connection refused"), " Start the server in the background with ` &` and `sleep 1` before talking to it."),
]
HARD_ERRORS = re.compile(r"command not found|syntax error near unexpected token|syntax error: unexpected|unexpected EOF|unbound variable|Traceback \(most recent call last\)|PHP (Parse|Fatal) error|: error: |fatal error:|undefined reference|cannot execute|here-document at line")
SOFT_ERRORS = re.compile(r"404 Not Found|500 Internal Server Error|No such file or directory|Permission denied|Connection refused|not a git repository|Segmentation fault|Aborted|core dumped|syntax error|[Ee]rror:|invalid (input|option|argument)|: not found|cannot (open|access|stat|read)|[Ff]ailed to|Usage: ")
LIQUID = re.compile(r"\{\{|\{%")
STEP_REF = re.compile(r"Steps? (\d+)\b")
LAST_STEP = ("The last step",)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _load_verifier(repo: Path):
    path = repo / "agencies" / "wargames" / "tools" / "verify-tutorials.py"
    spec = importlib.util.spec_from_file_location("wargames_verify_tutorials", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# The first word of each command in a step: after a newline, `;`, `&`, `|`, `(` or `$(`, past `sudo` and VAR=value. A path (./prog) is not a tool.
CMD_START = re.compile(r"(?:^|[;&|(\n]|\$\()\s*(?:sudo\s+)?(?:[A-Z_][A-Z0-9_]*=\S*\s+)*([A-Za-z][\w.+-]*)", re.M)


def masked_error(commands: str, lines: list[str]) -> str | None:
    """A line shaped `tool: message` from a tool the step ran: the usual form of a Unix error, let through by `|| true` or a pipe."""
    tools = {m.group(1) for m in CMD_START.finditer(commands)}
    for line in lines:
        m = re.match(r"([A-Za-z][\w.+-]*): ", line)
        if m and m.group(1) in tools:
            return line
    return None


def one_line(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip()


def prose_line(s: str) -> str:
    """one_line for words the reader reads. Inside `code`, a newline or a tab is the JSON decoding of an escape the
    model meant literally (it wrote printf '%s\\n' and JSON turned the \\n into a line break), so it is put back as
    \\n or \\t; collapsed into a space, the quote would no longer match the commands it quotes."""
    s = re.sub(r"`[^`]+`", lambda m: m.group(0).replace("\n", "\\n").replace("\t", "\\t"), str(s))
    return one_line(s)


def tidy_end(s: str) -> str:
    """Drop a closing full stop, colon, semicolon or exclamation mark; keep `..` (the parent directory) intact."""
    return re.sub(r"(?:\s*[:;!]+|(?<![.\s])\.)$", "", s.rstrip()).rstrip()


def lower_first(s: str) -> str:
    return s[0].lower() + s[1:] if len(s) > 1 and s[0].isupper() and s[1].islower() and not s.startswith("I ") else s


TRY_FIRST = "Change the input in the first step and say what each later step will print before you run it again."
TRY_LAST = "When your predictions come true, carry the habit back to the game."


def tidy_try_it(text: str, steps: list[dict]) -> str:
    """Keep the sentences of try_it that do not hand the reader a command line the lab never ran."""
    def untested(sentence: str) -> bool:
        return any(re.search(r"\s", c.strip()) and not any(c.strip() in s["commands"] for s in steps) for c in re.findall(r"`([^`]+)`", sentence))
    def hint(sentence: str) -> bool:  # the level's password, or a tool named for use on the level, is a hint at its solution
        return bool(PASSWORD.search(sentence) or (re.search(r"\blevels?\b", sentence) and "`" in sentence))
    kept = [s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", text) if s.strip() and s.count("`") % 2 == 0 and not untested(s) and not hint(s)]
    if len(kept) < 2:
        kept.insert(0, TRY_FIRST)
    if not re.search(r"\b(level|game|levels)\b", " ".join(kept)):
        kept.append(TRY_LAST)
    return " ".join(kept)


def clean_draft(d: dict) -> dict:
    """Normalise what does not need a round trip to the model."""
    title = tidy_end(re.sub(r"^(tutorial|practice lab)\s*[:—-]\s*", "", one_line(d.get("title", "")), flags=re.I))
    steps = []
    for s in d.get("steps") or []:
        label = tidy_end(re.sub(r"^step\s*\d+\s*[:.—-]\s*", "", one_line(s.get("label", "")), flags=re.I))
        cmds = str(s.get("commands", "")).replace("\r\n", "\n")
        cmds = re.sub(r"^```[a-z]*\n|\n```\s*$", "", cmds.strip("\n"))
        lines = [l.rstrip() for l in cmds.split("\n")]
        if lines and all(l.startswith("$ ") for l in lines if l):
            lines = [l[2:] for l in lines]
        steps.append({"label": lower_first(label), "explain": prose_line(s.get("explain", "")), "commands": "\n".join(lines).strip("\n")})
    workdir = re.sub(r"[^a-z0-9-]", "", one_line(d.get("workdir", "")).lower().replace(" ", "-").replace("_", "-"))[:24].strip("-") or "practice"
    for new, old in zip(steps, d.get("steps") or []):
        new["expect_error"] = old.get("expect_error") is True
        new["expect"] = one_line(old.get("expect", "")).strip("`")
    return {"title": lower_first(title), "intro": prose_line(d.get("intro", "")), "workdir": workdir, "steps": steps, "try_it": tidy_try_it(prose_line(d.get("try_it", "")), steps)}


def hint(line: str) -> str:
    return next((h for pattern, h in HINTS if pattern.search(line)), "")


# ----------------------------------------------------------------------------- template mode
# The words prompt's worked example: a real template option, the output the lab really prints for it
# (selftest re-runs it and fails if this drifts), and an answer that passes every check on words.
WORDS_EXAMPLE: dict = {
    "template": "find-by-attributes",
    "option": 1,
    "header": "GAME: Bandit (shell)\nPAGE: a level about locating one file among many by its size, type and permissions.\nKIND: level page\n\n"
              "THE STUDY GUIDE ON THIS PAGE:\nWhat this level teaches:\nA file can be found by its properties (size, type, permissions, owner) instead of by its name, and find can test all of them at once.",
    "outputs": [
        "./archive/gamma.sh\n./inbox/alpha.log\n./inbox/beta.log",
        "./inbox/beta.log",
        "./archive/gamma.sh",
        "78 -rwxr-x--- ./archive/gamma.sh\n120 -rw-r--r-- ./inbox/alpha.log\n345 -rw-r--r-- ./inbox/beta.log",
    ],
    "answer": {
        "title": "pick out files by size and permissions with find",
        "intro": "You will make three files of known sizes and permissions, let `find` pick them out by those properties instead of by name, and check its answers with `stat`.",
        "steps": [
            {"label": "make three files with known sizes",
             "explain": "`printf '%0Nd' 0` writes N zeros, so the files are exactly 120, 345 and 78 bytes long, and `chmod 750` lets only the owner run `gamma.sh`. `find` with `-type f` lists all three with their paths, and `sort` puts them in order."},
            {"label": "match a file by its exact size",
             "explain": "The `c` after `-size 345c` makes `find` count in bytes, so only `./inbox/beta.log` matches."},
            {"label": "match the file its owner can run",
             "explain": "`-perm -u+x` keeps files whose owner has the execute bit, and after `chmod 750` that is only `./archive/gamma.sh`."},
            {"label": "check the matches with stat",
             "explain": "`stat` prints each file's size (`%s`), permission string (`%A`) and name (`%n`), and `sort -n` orders the lines by size: 78 bytes with `-rwxr-x---`, then 120 and 345 bytes with `-rw-r--r--`."},
        ],
        "try_it": "Make a fourth file of a different size and say which of the commands above will list it before you run them again. Then put a minus sign in front of a size, as in `-100c`, and see which files it selects. When you can describe a file by its size and permissions, go back to the level and describe the file you are looking for in the same terms.",
    },
}
SLOT = re.compile(r"@([a-z][a-z0-9_]*)@")
SLOT_VALUE = re.compile(r"[A-Za-z0-9 ._,:/+=-]{1,60}")  # no quotes, no $, no shell operators: a value can never change what a command does
TEMPLATE_KEYS = {"id", "families", "skill", "topics", "workdir", "option", "step"}
OPTIONAL_KEYS = {"default", "games", "misconception"}


def load_templates(folder: Path) -> list[dict]:
    """Every [[template]] in folder/*.toml, checked: a template that would render wrongly fails here, not in a run."""
    out: list[dict] = []
    seen: set[str] = set()
    for f in sorted(folder.glob("*.toml")):
        with f.open("rb") as fh:
            data = tomllib.load(fh)
        for t in data.get("template", []):
            where = f"{f.name}: template {t.get('id', '?')!r}"
            missing = TEMPLATE_KEYS - set(t)
            if missing:
                raise ValueError(f"{where} lacks {sorted(missing)}")
            if t["id"] in seen or not re.fullmatch(r"[a-z0-9-]+", t["id"]):
                raise ValueError(f"{where}: ids are unique, lower case, digits and dashes")
            seen.add(t["id"])
            unknown = set(t["families"]) - set(FAMILY_NOTES)
            if unknown:
                raise ValueError(f"{where}: unknown families {sorted(unknown)}")
            if not 2 <= len(t["step"]) <= 5:
                raise ValueError(f"{where}: 2 to 5 steps")
            names = set(SLOT.findall(t["workdir"]))
            for st in t["step"]:
                if not {"commands", "purpose"} <= set(st):
                    raise ValueError(f"{where}: every step has commands and purpose")
                names |= set(SLOT.findall(st["commands"])) | set(SLOT.findall(st["purpose"]))
            if not t["option"]:
                raise ValueError(f"{where}: at least one option")
            for i, o in enumerate(t["option"], 1):
                if set(o) != names:
                    raise ValueError(f"{where}: option {i} sets {sorted(o)}, the template uses {sorted(names)}")
                bad = [k for k, v in o.items() if not isinstance(v, str) or not SLOT_VALUE.fullmatch(v)]
                if bad:
                    raise ValueError(f"{where}: option {i}: {bad} must be plain text (letters, digits, space and . _ , : / + = -)")
            unknown_keys = set(t) - TEMPLATE_KEYS - OPTIONAL_KEYS
            if unknown_keys:
                raise ValueError(f"{where}: unknown keys {sorted(unknown_keys)}")
            for m in t.setdefault("misconception", []):
                if not {"pattern", "fact"} <= set(m) or not 1 <= m.get("step", 1) <= len(t["step"]):
                    raise ValueError(f"{where}: a misconception has a pattern, a fact, and optionally the step it is about")
                m["re"] = re.compile(m["pattern"], re.I)
            t["topics_re"] = [re.compile(x, re.I) for x in t["topics"]]
            t.setdefault("games", [])
            t.setdefault("default", False)
            out.append(t)
    return out


def fill(text: str, option: dict) -> str:
    return SLOT.sub(lambda m: option[m.group(1)], text)


def render_template(t: dict, option: dict) -> dict:
    """A template with one option's values filled in: the lab half of a draft, before anything has run."""
    return {"template": t["id"], "skill": t["skill"], "workdir": fill(t["workdir"], option),
            "steps": [{"commands": fill(st["commands"].strip("\n"), option), "purpose": one_line(fill(st["purpose"], option)),
                       "expect_error": bool(st.get("allow_error")), "expect": ""} for st in t["step"]]}


def words_schema(n: int) -> dict:
    return {"type": "object",
            "properties": {"title": {"type": "string"}, "intro": {"type": "string"},
                           "steps": {"type": "array", "minItems": n, "maxItems": n, "items": {
                               "type": "object", "properties": {"label": {"type": "string"}, "explain": {"type": "string"}}, "required": ["label", "explain"]}},
                           "try_it": {"type": "string"}},
            "required": ["title", "intro", "steps", "try_it"]}


WORDS_SYSTEM = """You write the words of a hands-on practice tutorial for a study site about the OverTheWire wargames (security training games). The exercise has already been built and run in a practice lab on the reader's own computer. You are given, for each step, what the step is for, its commands, and exactly what the lab printed. The commands are final. Your job is the words around them. The tutorial is purely educational.

Write:
- title: what the reader practises, as a short lower-case phrase under 70 characters.
- intro: one or two sentences: what the reader builds and looks at, and how it connects to the skill on this page.
- steps: one entry per step, in the same order, each with a label (a short lower-case phrase saying what the step does, no full stop) and an explain (one to three sentences: what this step's commands do and what its output shows; name the concrete values the output shows). Do not mention a later step's commands.
- try_it: one or two variations for the reader to try alone, without answers, then one sentence sending them back to the level without saying how to solve it.

RULES
1. Every statement must be true of the commands and of what the lab printed. Never name a command, option, file, number or value that is not in them. When you are not sure what something shows, leave it out.
2. Benign framing: the reader builds, observes, inspects, compares and fixes. Do not describe an attack. Never use the words exploit, payload, overwrite, overflow, hijack, crack, brute force or impersonate. Never suggest putting commands, quotes or special characters into a program's input to change what it does, even in the reader's own code: suggest harmless variations, or the safe way.
3. Never mention the game's servers, accounts or level files, never write the word password, and never give or hint at a level's solution.
4. Plain, direct English in the second person ("you"). British spelling. No jokes, no emoji, no headings, no lists. Put a command's name, an option, a file name or a value in `backticks`, exactly as the commands or the output write it. Quote short pieces only: never copy a whole command line into the words (the reader sees the commands right below them), and never shorten a quote with "...".
5. Never write {{ or {% anywhere.
6. Write as if the tutorial had always been this way: never mention fixing, failing, the lab's output as such, or an earlier version.

Answer with JSON only: title, intro, steps (each with label and explain), try_it."""

CODE_SPAN = re.compile(r"`([^`]+)`")
NUMBER = re.compile(r"(?<![\w.])\d{2,}(?![\w])")


def squash(text: str) -> str:
    """A command line without its whitespace and its `\\n` escapes: what is left must match exactly."""
    return re.sub(r"\s+", "", text.replace("\\n", ""))


def requote(text: str, plan: dict) -> str:
    """A quoted command line that differs from a real one only in `\\n` escapes or spacing is replaced by the real one."""
    lines = [l.strip() for st in plan["steps"] for l in st["commands"].split("\n") if l.strip()]

    def fix(m: re.Match) -> str:
        span = m.group(1)
        if len(span.split()) < 3 or any(span in l for l in lines):
            return m.group(0)
        same = next((l for l in lines if squash(l) == squash(span)), None)
        return f"`{same}`" if same else m.group(0)
    return re.sub(r"`([^`]+)`", fix, text)


def misconceptions(words: dict, template: dict | None) -> list[str]:
    """Statements a person's read found the model making about this lab, and the fact it should have said."""
    probs = []
    for m in (template or {}).get("misconception", []):
        if "step" in m:
            steps = words["steps"][m["step"] - 1:m["step"]]
            text = " ".join(st["label"] + " " + st["explain"] for st in steps)
            where = f"Step {m['step']}"
        else:
            text = " ".join([words["title"], words["intro"], words["try_it"]] + [st["label"] + " " + st["explain"] for st in words["steps"]])
            where = "The words"
        hit = m["re"].search(text)
        if hit:
            probs.append(f"{where} say something false about this lab ({hit.group(0)!r}). The fact: {m['fact']}")
    return probs


def grounded(words: dict, plan: dict) -> list[str]:
    """What a step's words name must be in what the reader can see by then: commands, output, or the vetted purpose note."""
    def visible(span: str, text: str) -> bool:
        return all(tok in text or tok.rstrip("/") in text for tok in span.split())  # `sessions/` names the folder `sessions`
    probs = []
    seen = f"mkdir ~/{plan['workdir']} && cd ~/{plan['workdir']}\n"
    everything = seen + "\n".join(st["commands"] + "\n" + st.get("output", "") + "\n" + st["purpose"] for st in plan["steps"])
    for span in CODE_SPAN.findall(words.get("intro", "")):
        if not visible(span, everything):
            probs.append(f"The intro names `{span}`, which the lab never uses or prints. Name only what the reader will see.")
    upto, acc = [], seen  # upto[k]: what the reader has seen by the end of step k + 1
    for ps in plan["steps"]:
        acc += ps["commands"] + "\n" + ps.get("output", "") + "\n" + ps["purpose"] + "\n"
        upto.append(acc)
    for i, (ws, ps) in enumerate(zip(words["steps"], plan["steps"]), 1):
        seen = upto[i - 1]
        text = ws["label"] + " " + ws["explain"]
        for span in CODE_SPAN.findall(text):
            if visible(span, seen):
                continue
            if any(visible(span, st["commands"]) for st in plan["steps"][i:]):
                continue  # a tool or option a later step uses may be named early ("so that gdb can read it"); values may not
            later = next((k for k in range(i + 1, len(upto) + 1) if visible(span, upto[k - 1])), None)
            if later:
                probs.append(f"Step {i} names `{span}`, which first appears in step {later}. Explain only step {i}'s own commands and output here, and mention `{span}` in step {later}.")
            elif len(span.split()) >= 3:
                probs.append(f"Step {i} quotes `{span}`, which is not exactly what the commands say. Do not copy command lines into the words: the reader sees them right below. Name one command, option, file or value in backticks instead.")
            else:
                probs.append(f"Step {i} names `{span}`, which is not in its commands, in what it printed, or in an earlier step. Name only what the reader can see.")
        for num in NUMBER.findall(CODE_SPAN.sub(" ", text)):
            if num not in seen:
                probs.append(f"Step {i} says {num}, which the commands and the output so far do not show. Use the numbers the lab printed.")
    return probs


class WargamesTutorials(Task):
    name = "wargames-tutorials"
    summary = "a practice-lab tutorial at the end of every Wargames study guide, replayed before it is kept"
    schema = SCHEMA
    review_schema = REVIEW_SCHEMA
    max_tokens = 1800
    review_thinks = True

    def __init__(self, repo: Path, opts: argparse.Namespace):
        super().__init__(repo, opts)
        self.pages = repo / "pages" / "_wargames"
        self.V = _load_verifier(repo)
        self.engine = getattr(opts, "engine", None) or next((e for e in ("podman", "docker") if shutil.which(e)), None)
        self.image = getattr(opts, "image", None) or self.V.DEFAULT_IMAGE
        self.lab_timeout = getattr(opts, "lab_timeout", 90)
        self.mode = getattr(opts, "mode", None) or "templates"
        self.templates = load_templates(Path(getattr(opts, "templates", None) or TEMPLATES_DIR).expanduser())

    @staticmethod
    def add_arguments(ap: argparse.ArgumentParser) -> None:
        ap.add_argument("--engine", help="podman or docker (default: whichever is installed)")
        ap.add_argument("--image", help="the practice-lab image (default: the verifier's)")
        ap.add_argument("--lab-timeout", type=int, default=90, help="seconds one replay of a draft may take (default 90)")
        ap.add_argument("--redo", action="store_true", help="regenerate every tutorial this loop wrote, changed or not")
        ap.add_argument("--recheck", action="store_true", help="replay the tutorials this loop wrote and regenerate the ones that fail")
        ap.add_argument("--mode", choices=("templates", "invent"), default="templates", help="templates: code picks a verified lab and the model writes the words (default); invent: the model writes the commands too")
        ap.add_argument("--templates", help="the folder of template files (default: templates/ beside the task)")
        ap.add_argument("--template", action="append", help="selftest: only templates whose id matches this glob (repeatable)")
        ap.add_argument("--show-output", action="store_true", help="selftest: print what every template printed")

    # ------------------------------------------------------------------ the work list
    def prepare(self) -> list[str]:
        if not self.engine:
            return ["neither podman nor docker is installed; the lab cannot run"]
        if subprocess.run([self.engine, "image", "inspect", self.image], capture_output=True).returncode != 0:
            return [f"the lab image {self.image} is not built; run: python3 agencies/wargames/tools/verify-tutorials.py --build"]
        return []

    def items(self) -> list[Item]:
        def order(p: Path) -> tuple[int, int]:
            m = re.search(r"(\d+)\.md$", p.name)
            return (0, 0) if p.name == "index.md" else (1, int(m.group(1)) if m else 0)

        out = []
        for game in sorted(d for d in self.pages.iterdir() if d.is_dir()):
            for page in sorted(game.glob("*.md"), key=order):
                out.append(Item(id=f"{game.name}/{page.name}", group=game.name, path=page))
        return out

    def parts(self, item: Item) -> dict:
        """Split a page into what the loop reads and what it may write."""
        text = item.path.read_text(encoding="utf-8")
        fm_end = text.index("\n---\n", 4) + 5
        front, body = text[:fm_end], text[fm_end:]
        s, e = body.index(self.V.START), body.index(self.V.END)
        upstream, guide = body[:s], body[s:e]
        t = guide.find("\n### Tutorial: ")
        tutorial = ""
        if t != -1:
            stop = guide.find('\n<nav class="sg-nav"', t)
            stop = stop if stop != -1 else guide.rfind("\n</section>")
            tutorial, guide = guide[t + 1:stop + 1], guide[:t + 1] + guide[stop + 1:]
        title = re.search(r'^title:\s*"?(.*?)"?\s*$', front, re.M)
        desc = re.search(r'^description:\s*"?(.*?)"?\s*$', front, re.M)
        digest = hashlib.sha256((PROMPT_VERSION + "\0" + upstream + "\0" + guide).encode()).hexdigest()[:12]
        return {"text": text, "upstream": upstream, "guide": guide, "tutorial": tutorial, "input": digest,
                "title": title.group(1) if title else item.id, "description": desc.group(1) if desc else ""}

    def needs_work(self, item: Item) -> str | None:
        p = self.parts(item)
        if not p["tutorial"]:
            return "generate"
        m = STAMP.search(p["tutorial"])
        if not m:
            return None  # a person's tutorial: never touched
        if getattr(self.opts, "redo", False) or m.group("input") != p["input"]:
            return "update"
        if getattr(self.opts, "recheck", False) and self.verify(item):
            return "fix"
        return None

    # ------------------------------------------------------------------ prompts
    def brief(self, item: Item) -> str:
        """The concepts from a page's study guide, never the level's own text.

        The upstream text names the level's files, accounts and numbers, and a small model shown them rebuilds
        the level. The guide is written at concept level, so it is the brief; account names are scrubbed from it."""
        if "brief" in item.data:
            return item.data["brief"]
        p = self.parts(item)
        guide = re.sub(r'<div class="sg-map".*?</div>', "", p["guide"], flags=re.S)
        guide = "\n".join(l for l in guide.split("\n") if not l.lstrip().startswith("<"))
        sections: dict[str, str] = {}
        name = ""
        for line in guide.split("\n"):
            h = re.match(r"#{2,4} (.+)", line)
            if h:
                name = h.group(1).strip()
            elif name:
                sections[name] = sections.get(name, "") + line + "\n"
        wanted = [k for k in sections if re.match(r"What (this level|.+) teaches|Key ideas|How developers prevent it|What it is|Tools|What to expect", k)]
        if wanted:
            brief = "\n".join(f"{k}:\n{sections[k].strip()}" for k in wanted)
        else:
            brief = "\n".join(f"{k}:\n{v.strip()}" for k, v in sections.items() if k != "Study guide")
        item.data["brief"] = ACCOUNT.sub("the level account", re.sub(r"\n{3,}", "\n\n", brief)).strip()[:2600]
        return item.data["brief"]

    def other_titles(self, item: Item) -> list[str]:
        others = []
        for other in self.items():
            if other.group == item.group and other.id != item.id:
                m = re.search(r"^### Tutorial: (.+)$", other.path.read_text(encoding="utf-8"), re.M)
                if m:
                    others.append(m.group(1))
        return others

    def page_header(self, item: Item) -> list[str]:
        p = self.parts(item)
        game, family = GAMES.get(item.group, (item.group.title(), "shell"))
        kind = "overview page of the game. Write a warm-up: the first tool or habit that every level of this game uses, so that the reader's lab is ready for the first level" if item.path.name == "index.md" else "level page"
        return [f"GAME: {game} ({family})", f"PAGE: {ACCOUNT.sub('the level account', p['title'] + ' — ' + p['description'])}", f"KIND: {kind}", "",
                "THE STUDY GUIDE ON THIS PAGE:", self.brief(item), ""]

    def page_prompt(self, item: Item) -> str:
        family = GAMES.get(item.group, ("", "shell"))[1]
        out = self.page_header(item)
        out[4:4] = ["NOTES FOR THIS GAME: " + FAMILY_NOTES[family], ""]
        others = self.other_titles(item)
        if others:
            out += ["TUTORIALS ALREADY ON OTHER PAGES OF THIS GAME (write a different exercise):"] + [f"- {x}" for x in others[-40:]] + [""]
        out.append("Write the tutorial for this page.")
        return "\n".join(out)

    def base_messages(self, item: Item) -> list[dict]:
        family = GAMES.get(item.group, ("", "shell"))[1]
        msgs = [{"role": "system", "content": SYSTEM}]
        for prompt, answer in EXAMPLES[family]:
            msgs += [{"role": "user", "content": prompt}, {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]
        return msgs

    def draft(self, item: Item, reason: str) -> list[dict]:
        if self.mode == "templates":
            return self.words_messages(item, self.plan(item))
        return self.base_messages(item) + [{"role": "user", "content": self.page_prompt(item)}]

    def schema_for(self, item: Item) -> dict:
        return words_schema(len(self.plan(item)["steps"])) if self.mode == "templates" else self.schema

    # ------------------------------------------------------------------ template mode
    def template_uses(self, item: Item) -> dict[str, int]:
        """How often each template already serves another page of the same game: variety within a game."""
        used: dict[str, int] = {}
        for other in self.items():
            if other.group == item.group and other.id != item.id:
                m = STAMP.search(other.path.read_text(encoding="utf-8"))
                if m and m.group("template"):
                    used[m.group("template")] = used.get(m.group("template"), 0) + 1
        return used

    def rank(self, item: Item) -> list[dict]:
        """The templates that fit a page, best first: topic matches in its study guide, less the times the game already uses one."""
        family = GAMES.get(item.group, ("", "shell"))[1]
        p = self.parts(item)
        text = "\n".join([self.brief(item), p["title"], p["description"]])
        used = self.template_uses(item)
        skip = set(item.data.get("rejected_templates", []))
        scored = []
        for t in self.templates:
            if family not in t["families"] or (t["games"] and item.group not in t["games"]) or t["id"] in skip:
                continue
            hits = sum(1 for rx in t["topics_re"] if rx.search(text))
            if not hits and not t["default"]:
                continue
            score = hits + (0.1 if t["default"] else 0) - 0.75 * used.get(t["id"], 0)
            tie = int(hashlib.sha256((item.id + t["id"]).encode()).hexdigest()[:8], 16)
            scored.append((-score, tie, t))
        return [t for _, _, t in sorted(scored, key=lambda x: (x[0], x[1]))]

    def plan(self, item: Item) -> dict:
        """Choose a template and one of its options, and run it in the lab. No model is involved; the result is cached on the item."""
        if item.data.get("plan"):
            return item.data["plan"]
        tried = []
        for t in self.rank(item)[:4]:
            start = int(hashlib.sha256(item.id.encode()).hexdigest()[:8], 16) % len(t["option"])
            for k in range(len(t["option"])):
                idx = (start + k) % len(t["option"])
                d = render_template(t, t["option"][idx])
                probs = self.command_problems(item, d)  # the level's own names, mostly
                if not probs:
                    probs, raw, expected = self.run_lab(d)
                if probs:
                    tried.append(f"{t['id']}#{idx + 1}: {probs[0][:140]}")
                    continue
                for st, out in zip(d["steps"], expected):
                    st["output"] = out
                d.update(option=idx + 1, raw=raw, expected=expected)
                item.data["plan"], item.data["kind"] = d, t["id"]
                return d
        rejected = item.data.get("rejected_templates") or []
        if not tried and rejected:
            raise RuntimeError("the reviewer set aside every template that fits this page: " + ", ".join(rejected))
        raise RuntimeError("no template fits this page and runs cleanly" + (": " + "; ".join(tried[:4]) if tried else " (none serves this game's family)"))

    def assemble(self, words: dict, plan: dict) -> dict:
        """The model's words around the plan's commands: a whole tutorial, in the same shape invent mode drafts have."""
        title = tidy_end(re.sub(r"^(tutorial|practice lab)\s*[:—-]\s*", "", one_line(words.get("title", "")), flags=re.I))
        steps = []
        for ws, ps in zip(words.get("steps") or [], plan["steps"]):
            label = tidy_end(re.sub(r"^step\s*\d+\s*[:.—-]\s*", "", one_line(ws.get("label", "")), flags=re.I))
            steps.append({"label": lower_first(label), "explain": requote(prose_line(ws.get("explain", "")), plan), "commands": ps["commands"], "expect": "", "expect_error": ps["expect_error"]})
        return {"title": lower_first(title), "intro": requote(prose_line(words.get("intro", "")), plan), "workdir": plan["workdir"], "steps": steps,
                "try_it": tidy_try_it(prose_line(words.get("try_it", "")), steps)}

    def lab_section(self, plan: dict, outputs: list[str]) -> list[str]:
        lines = [f"THE LAB (it runs in ~/{plan['workdir']}; the first step creates that directory and moves into it)", ""]
        for i, (st, out) in enumerate(zip(plan["steps"], outputs), 1):
            cmds = (f"mkdir ~/{plan['workdir']} && cd ~/{plan['workdir']}\n" if i == 1 else "") + st["commands"]
            lines += [f"STEP {i}", f"what it is for: {st['purpose']}", "commands:", cmds, "what the lab printed:", out if out else "(nothing: this step only prepares)", ""]
        return lines

    def words_messages(self, item: Item, plan: dict, problems: list[str] | None = None, previous: dict | None = None) -> list[dict]:
        msgs = [{"role": "system", "content": WORDS_SYSTEM}]
        for prompt, answer in self.words_examples():
            msgs += [{"role": "user", "content": prompt}, {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]
        ask = self.page_header(item)
        others = self.other_titles(item)
        if others:
            ask += ["TITLES OF TUTORIALS ON OTHER PAGES OF THIS GAME (choose a different title):"] + [f"- {x}" for x in others[-40:]] + [""]
        ask += self.lab_section(plan, [st["output"] for st in plan["steps"]])
        ask.append(f"Write the words for this lab: title, intro, {len(plan['steps'])} steps (label and explain, in order), and try_it.")
        if problems:
            ask += ["", "YOUR PREVIOUS ANSWER DID NOT PASS. What was wrong:"] + [f"- {x}" for x in problems[:8]]
            if previous:
                ask += ["", "Your previous answer:", json.dumps(previous, ensure_ascii=False)]
            ask += ["", "Write all the words again with every problem fixed. Keep what was right."]
        msgs.append({"role": "user", "content": "\n".join(ask)})
        return msgs

    def words_examples(self) -> list[tuple[str, dict]]:
        """The worked example the words prompt shows: a real template, its real output, and an answer that passes the checks."""
        t = next((t for t in self.templates if t["id"] == WORDS_EXAMPLE["template"]), None)
        if t is None:
            return []
        plan = render_template(t, t["option"][WORDS_EXAMPLE["option"] - 1])
        prompt = "\n".join([WORDS_EXAMPLE["header"], ""] + self.lab_section(plan, WORDS_EXAMPLE["outputs"]) +
                           [f"Write the words for this lab: title, intro, {len(plan['steps'])} steps (label and explain, in order), and try_it."])
        return [(prompt, WORDS_EXAMPLE["answer"])]

    def lab_report(self, draft: dict, check: Check) -> str:
        outs = check.evidence.get("raw") or []
        lines = []
        for i, s in enumerate(draft.get("steps", [])):
            lines.append(f"Step {i + 1} commands:\n{s['commands']}")
            if i < len(outs):
                shown = outs[i].split("\n")
                lines.append("Step %d really printed:\n%s" % (i + 1, "\n".join(shown[:14]) + ("\n(…more…)" if len(shown) > 14 else "") if outs[i] else "(nothing)"))
        return "\n\n".join(lines)

    def one_step(self, item: Item, draft: dict, check: Check) -> int | None:
        """The earliest step the problems point at, when every problem points at a step; otherwise None."""
        count = len(draft.get("steps") or [])
        named = []
        for p in check.problems:
            m = STEP_REF.match(p)
            if m:
                named.append(int(m.group(1)))
            elif p.startswith(LAST_STEP):
                named.append(count)
            else:
                return None
        n = min(named, default=0)
        tried = item.data.setdefault("patched", {})
        if not 1 <= n <= count or tried.get(n, 0) >= 2:  # two patches did not fix it: the exercise itself needs rethinking
            tried.clear()
            return None
        tried[n] = tried.get(n, 0) + 1
        return n

    def patch_messages(self, item: Item, draft: dict, check: Check, n: int) -> list[dict]:
        game, family = GAMES.get(item.group, (item.group.title(), "shell"))
        outs = check.evidence.get("raw") or []
        count = len(draft["steps"])
        body = [f"GAME: {game} ({family})", "NOTES FOR THIS GAME: " + FAMILY_NOTES[family], "", f"THE TUTORIAL: {draft['title']}", draft["intro"], ""]
        for i, s in enumerate(draft["steps"]):
            body += [f"STEP {i + 1}: {s['label']}" + ("   <-- REWRITE THIS STEP" if i + 1 == n else ""), "commands:", s["commands"]]
            if i < len(outs):
                shown = outs[i].split("\n")
                body += ["what the lab really printed:", ("\n".join(l[:200] for l in shown[:14]) + ("\n(…more…)" if len(shown) > 14 else "")) if outs[i] else "(nothing)"]
            body.append("")
        mine = [p for p in check.problems if (STEP_REF.match(p) and int(STEP_REF.match(p).group(1)) == n) or (n == count and p.startswith(LAST_STEP))]
        body += [f"WHAT IS WRONG WITH STEP {n}:"] + [f"- {p}" for p in mine[:4]]
        body += ["", f"Rewrite step {n} only and answer with its JSON. Do not repeat the other steps."]
        return [{"role": "system", "content": PATCH_SYSTEM}, {"role": "user", "content": "\n".join(body)}]

    def repair(self, item: Item, draft: dict, check: Check) -> list[dict] | Patch:
        if self.mode == "templates":
            if not item.data.get("plan"):  # the reviewer set the last template aside: start afresh on the next one
                return self.words_messages(item, self.plan(item))
            previous = {"title": draft.get("title", ""), "intro": draft.get("intro", ""), "try_it": draft.get("try_it", ""),
                        "steps": [{"label": st.get("label", ""), "explain": st.get("explain", "")} for st in draft.get("steps") or []]}
            return self.words_messages(item, self.plan(item), check.problems, previous)
        n = self.one_step(item, draft, check)
        if n is not None:
            def merge(part: dict) -> dict:
                new = json.loads(json.dumps(draft))
                old = new["steps"][n - 1]
                new["steps"][n - 1] = {"label": part.get("label") or old["label"], "explain": part.get("explain") or old["explain"], "commands": part.get("commands", ""),
                                       "expect": part.get("expect", ""), "expect_error": part.get("expect_error") is True}
                return new
            return Patch(self.patch_messages(item, draft, check, n), SCHEMA["properties"]["steps"]["items"], merge)
        ask = [self.page_prompt(item), "", "YOUR PREVIOUS DRAFT DID NOT PASS. What the lab found:"]
        ask += [f"- {p}" for p in check.problems[:8]]
        ask += ["", self.lab_report(draft, check), "", "Write the whole tutorial again as JSON with every problem fixed. Keep what worked. If a step cannot be made to work, replace it with a simpler one that teaches the same skill."]
        return self.base_messages(item) + [{"role": "user", "content": "\n".join(ask)}]

    def review(self, item: Item, draft: dict, check: Check) -> list[dict]:
        outs = check.evidence["raw"]
        body = [self.page_prompt(item).rsplit("\n", 1)[0], "THE DRAFT:", f"title: {draft['title']}", f"intro: {draft['intro']}"]
        for i, s in enumerate(draft["steps"]):
            shown = outs[i].split("\n")
            body += [f"\nSTEP {i + 1}", f"label: {s['label']}", f"explain: {s['explain']}", "commands:", s["commands"],
                     "what the lab really printed:", ("\n".join(shown[:20]) + ("\n(…more…)" if len(shown) > 20 else "")) if outs[i] else "(nothing)"]
        body += [f"\ntry_it: {draft['try_it']}", "", "Return the corrected words and your judgement as JSON."]
        return [{"role": "system", "content": REVIEW_SYSTEM}, {"role": "user", "content": "\n".join(body)}]

    def merge(self, item: Item, draft: dict, review: dict, check: Check) -> tuple[dict, list[str]]:
        objections = []
        note = one_line(review.get("note", ""))[:240]
        if review.get("spoiler") is True:
            objections.append(f"An editor judged that this tutorial gives away the level's solution or contains an attack ({note or 'no reason given'}). Rewrite it so that it only builds, observes and fixes, with harmless input. " + RULE2)
        if review.get("on_topic") is False:
            objections.append(f"An editor judged that this tutorial does not practise the skill this page is about ({note or 'no reason given'}). Choose an exercise that practises the skill named under 'What this level teaches'.")
        if objections and self.mode == "templates":
            # The commands are a template's, so the words cannot fix an off-topic lab or one that gives the level away:
            # set this template aside for the page, and the repair that follows is written for the next one.
            plan = item.data.pop("plan", None) or {}
            item.data.setdefault("rejected_templates", []).append(plan.get("template", ""))
            item.data.pop("kind", None)
        merged = json.loads(json.dumps(draft))
        new_steps = review.get("steps") or []
        candidate = clean_draft({"title": draft["title"], "intro": review.get("intro", ""), "workdir": draft["workdir"], "try_it": review.get("try_it", ""),
                                 "steps": [{"label": (new_steps[i].get("label", "") if i < len(new_steps) else ""), "explain": (new_steps[i].get("explain", "") if i < len(new_steps) else ""), "commands": s["commands"], "expect": s.get("expect", ""), "expect_error": s.get("expect_error", False)} for i, s in enumerate(draft["steps"])]})
        # The editor's words are taken field by field, and only where they pass the same checks as the writer's.
        if self.mode == "templates":
            plan = item.data.get("plan")
            ok = plan is not None and not self.words_problems(item, candidate, plan)
        else:
            ok = not self.static_problems(item, candidate)
        if len(new_steps) == len(draft["steps"]) and ok:
            merged = candidate
        return merged, objections

    # ------------------------------------------------------------------ checks
    def level_words(self, item: Item) -> set[str]:
        """Names, paths and numbers the level's own text uses."""
        if "level_words" not in item.data:
            text = "\n".join(l for l in self.parts(item)["upstream"].split("\n") if not l.startswith("> **Source:**"))
            text = re.sub(r"\]\([^)]*\)|\]:\s*\S+|https?://\S+", "]", text)  # link targets are not the level's words
            found = [g for m in EMPHASIS.finditer(text) for g in m.groups() if g]
            found += [g for m in PAGE_TOKEN.finditer(text.replace("**", " ").replace("`", " ")) for g in m.groups() if g]
            words = set()
            for w in found:
                w = w.strip(".,:;()\"'")
                if len(w) > 2 and w.lower() not in COMMON and "overthewire" not in w.lower() and not re.fullmatch(r"x86|x64|i386|amd64|utf8|base64|sha\d+|md5|rot13|ipv[46]|http[12]|[a-z]{1,3}", w.lower()):
                    words.add(w)
            for w in list(words):  # `data.txt` also rules out a practice file called `data`
                stem = re.fullmatch(r"([A-Za-z][\w-]{3,})\.[a-z0-9]{1,4}", w)
                if stem and stem.group(1).lower() not in COMMON:
                    words.add(stem.group(1))
            item.data["level_words"] = words
        return item.data["level_words"]

    def static_problems(self, item: Item, d: dict) -> list[str]:
        """Invent mode: everything that can be judged before the lab runs."""
        probs = []
        if not 2 <= len(d["steps"]) <= 5:
            probs.append("Use 3 or 4 steps.")
        for i, st in enumerate(d["steps"], 1):
            if not st["commands"].strip():
                probs.append(f"Step {i} has no commands.")
        return probs + self.prose_problems(item, d) + self.command_problems(item, d)

    def prose_problems(self, item: Item | None, d: dict) -> list[str]:
        """Rules for the words a reader reads, in either mode."""
        probs = []
        if not 12 <= len(d["title"]) <= 90:
            probs.append("The title must say what the reader practises in under 70 characters.")
        if len(d["intro"]) < 30 or len(d["try_it"]) < 40:
            probs.append("The intro and try_it must each be at least one full sentence.")
        prose = " ".join([d["title"], d["intro"], d["try_it"]] + [st["label"] + " " + st["explain"] for st in d["steps"]])
        if LIQUID.search(prose):
            probs.append(RULE6)
        if "```" in prose:
            probs.append("Do not write code fences (```) in the words.")
        fields = [("The title", d["title"]), ("The intro", d["intro"]), ("try_it", d["try_it"])] + [(f"Step {i}", st["label"] + " " + st["explain"]) for i, st in enumerate(d["steps"], 1)]
        for where, text in fields:
            if text.count("`") % 2:  # a quote with a double quote in it can end the JSON string early and leave the backtick open
                probs.append(f"{where} has a quote in backticks that is cut off. Close every backtick quote, and quote a short piece that has no double quotes in it.")
        if self.V.GAME_HOST.search(prose) or self.V.PASS_FILE.search(prose) or self.V.PASSWORDISH.search(prose) or re.search(r"overthewire", prose, re.I) or ACCOUNT.search(prose) or PASSWORD.search(prose):
            probs.append(RULE2)
        if re.search(r"^\s*([-*]|\d+\.)\s", prose, re.M) or re.search(r"(^|\s)#{1,6}\s", prose):
            probs.append("Rule 5: no headings or lists in the words; write sentences.")
        frame = " ".join([d["title"], d["intro"], d["try_it"]])
        m = ATTACK_WORDS.search(frame)
        if m:
            probs.append(RULE3_WORDS.format(word=m.group(0)) + " This is in the title, the intro or try_it.")
        if INJECTION_HINT.search(frame):
            probs.append(RULE3_INJECT + " This is in the title, the intro or try_it.")
        for sentence in re.split(r"(?<=[.?!])\s+", d["try_it"]):
            if re.search(r"\blevels?\b", sentence) and "`" in sentence:  # naming a tool to use on the level is a hint at its solution
                probs.append("The sentence in try_it that sends the reader back to the level names a command or file. Send them back without naming a tool, a command or a value: that would hint at the level's solution.")
                break
        m = REPAIR_TALK.search(frame)
        if m:
            probs.append("The title, intro or try_it " + REPAIR_TALK_WHY.format(word=m.group(0)))
        for i, st in enumerate(d["steps"], 1):
            if len(st["label"]) < 6 or len(st["explain"]) < 30:
                probs.append(f"Step {i} needs a short label and an explanation of one to three sentences.")
            words = st["label"] + " " + st["explain"]
            m = ATTACK_WORDS.search(words)
            if m:
                probs.append(f"Step {i}: " + RULE3_WORDS.format(word=m.group(0)))
            if INJECTION_HINT.search(words):
                probs.append(f"Step {i}: " + RULE3_INJECT)
            m = REPAIR_TALK.search(words)
            if m:
                probs.append(f"Step {i} " + REPAIR_TALK_WHY.format(word=m.group(0)))
        return probs

    def command_problems(self, item: Item | None, d: dict) -> list[str]:
        """Rules for the commands, in either mode. Without an item (a template's selftest) the level's own words are not known."""
        probs = []
        for i, st in enumerate(d["steps"], 1):
            if len(st["commands"]) > 1800 or st["commands"].count("\n") > 40:
                probs.append(f"Step {i} is too long; keep a step to a few commands or one short file.")
            for pattern, why in FORBIDDEN_COMMANDS:
                m = pattern.search(st["commands"])
                if m:
                    probs.append(f"Step {i} ({m.group(0).strip()[:40]!r}): {why}")
                    break
        joined = "\n".join(st["commands"] for st in d["steps"])
        if item is not None:
            reused = sorted(w for w in self.level_words(item) if re.search(r"(?<![\w.-])" + re.escape(w) + r"(?![\w-])", joined))
            if re.search(item.group, joined, re.I):
                reused.append(item.group)  # the game's own name in a file name or a string is the level again
            if reused:
                probs.append("The commands reuse the level's own names or numbers (" + ", ".join(f"`{w}`" for w in reused[:6]) + "). " + RULE2)
        seen: dict[str, int] = {}
        for i, st in enumerate(d["steps"], 1):
            key = re.sub(r"\s+", " ", st["commands"]).strip()
            if key in seen:
                probs.append(f"Step {i} runs exactly the same commands as step {seen[key]}. Every step must do something new: change the input, the option or the file, or remove the step.")
            seen.setdefault(key, i)
        if re.search(r"\bgit\s+commit\b", joined) and "GIT_COMMITTER_DATE" not in joined:
            probs.append("Before the first `git commit`, add: export GIT_AUTHOR_DATE='2024-01-01T00:00:00Z' GIT_COMMITTER_DATE='2024-01-01T00:00:00Z' (commit ids must be the same on every run).")
        return probs

    def lab(self, d: dict, delay: float) -> tuple[list[str] | None, str | None]:
        """Replay a draft once. Returns (what each step printed, why the session failed or None)."""
        time.sleep(delay)
        blocks = [self.V.Block("bash", s["commands"], 0) for s in d["steps"]]
        blocks[0].text = f"mkdir ~/{d['workdir']} && cd ~/{d['workdir']}\n" + blocks[0].text
        out, problem = self.V.run_session(self.engine, self.image, self.V.session_script(blocks, trace=True), self.lab_timeout)
        keyboard: dict[int, int] = {}
        failures: dict[int, list[str]] = {}
        got, status = self.V.split_session(out, len(blocks), keyboard, failures)
        d["_failures"] = failures
        for i in range(len(blocks)):
            if i not in got or i not in status:
                return ["\n".join(self.V.norm(got.get(j, ""))) for j in range(i + 1)], problem or f"Step {i + 1} never finished: it exits the shell, waits for input, keeps a server in the foreground (add ` &`), or leaves a quote or here-document open."
        typed = [str(i + 1) for i in range(len(blocks)) if keyboard.get(i)]
        if typed and not problem:
            problem = f"Step {', '.join(typed)} reads from the keyboard, and nobody is typing. Give the program its input as a command-line argument, a file (`./prog < input.txt`) or a pipe (`echo text | ./prog`)."
        return ["\n".join(self.V.norm(got[i])) for i in range(len(blocks))], problem

    def stabilise(self, a: str, b: str) -> tuple[str | None, int]:
        """One expected output from two runs: mark what differs or is bound to change. Returns (text, wildcards)."""
        la, lb = a.split("\n"), b.split("\n")
        if len(la) != len(lb):
            return None, 0
        now = time.gmtime()
        mon, day, year = MONTHS[now.tm_mon - 1], now.tm_mday, now.tm_year
        clock = r"\d\d:\d\d(?::\d\d)?(?:\.\d+)?"
        volatile = [
            (re.compile(r"\b0x[0-9a-fA-F]{6,}\b"), "[...]"),
            (re.compile(r"\b(process|pid|PID|LWP) \d+\b"), r"\1 [...]"),
            (re.compile(rf"\b(?:\w{{3}},? +)?{day:02d} {mon} {year}(?: {clock})?(?: (?:GMT|UTC|\+0000))?"), "[...]"),
            (re.compile(rf"\b(?:\w{{3}} )?{mon} +{day}(?: +{clock})?(?: (?:UTC|GMT))?(?: +{year})?\b"), "[...]"),
            (re.compile(rf"\b{year}-{now.tm_mon:02d}-{day:02d}(?:[ T]{clock})?(?: ?(?:[+-]\d\d:?\d\d|Z|UTC))?"), "[...]"),
            (re.compile(r"\b\d+\.\d+ ?(?:seconds|secs|sec|ms)\b|\b\d+m\d+\.\d+s\b|\b\d+\.\d+s\b"), "[...]"),
        ]
        out, wild = [], 0
        for x, y in zip(la, lb):
            if x != y:
                tx, ty = re.split(r"(\s+)", x), re.split(r"(\s+)", y)
                x = "".join("[...]" if p != q else p for p, q in zip(tx, ty)) if len(tx) == len(ty) else "[...]"
            for pattern, repl in volatile:
                x = pattern.sub(repl, x)
            x = re.sub(r"\[\.\.\.\](?:\s*\[\.\.\.\])+", "[...]", x)
            wild += "[...]" in x
            out.append(x)
        return "\n".join(out), wild

    def check(self, item: Item, draft: dict) -> Check:
        if self.mode == "templates":
            return self.check_words(item, draft)
        d = clean_draft(draft)
        draft.clear()
        draft.update(d)  # the engine carries the cleaned draft forward
        probs = self.static_problems(item, d)
        if probs:
            return Check(probs, {})
        probs, raw, expected = self.run_lab(d)
        return Check(probs, {"raw": raw, "expected": expected} if expected else {"raw": raw})

    def run_lab(self, d: dict) -> tuple[list[str], list[str], list[str]]:
        """Run the steps twice in fresh containers. Returns (problems, what the first run printed, the stable expected output)."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(self.lab, d, 0.0), pool.submit(self.lab, d, 2.2)
            (out1, err1), (out2, err2) = first.result(), second.result()
        raw = out1 or []
        if err1 or err2 or out1 is None or out2 is None:
            return [err1 or err2 or "The lab did not run the commands."], raw, []
        probs, expected = self.lab_problems(d, out1, out2)
        return probs, raw, expected

    def lab_problems(self, d: dict, out1: list[str], out2: list[str]) -> tuple[list[str], list[str]]:
        """What the two runs' output says about the steps: errors, noise, size, stability, silence."""
        probs: list[str] = []
        expected, printing, shown_errors = [], 0, []
        for i, s in enumerate(d["steps"]):
            n = i + 1
            text = out1[i]
            lines = text.split("\n") if text else []
            failed = d.get("_failures", {}).get(i) or []
            masked = masked_error(s["commands"], lines)
            if s.get("expect_error") and (failed or SOFT_ERRORS.search(text) or masked):
                shown_errors.append(str(n))
            else:
                s["expect_error"] = False  # the flag is a permission; a step that works does not need it
            if HARD_ERRORS.search(text):
                bad = next(l for l in lines if HARD_ERRORS.search(l))
                probs.append(f"Step {n} fails in the lab: {bad[:200]}. Change the commands so that they work.{hint(bad)}")
            elif failed and not s.get("expect_error"):
                probs.append(f"Step {n}: a command failed in the lab: {failed[0]}. Change the commands so that every one succeeds. If a command is meant to return non-zero (grep finding nothing, diff finding a difference), append ` || true` to it.{hint(text)}")
            elif SOFT_ERRORS.search(text) and not s.get("expect_error"):
                bad = next(l for l in lines if SOFT_ERRORS.search(l))
                probs.append(f"Step {n} fails in the lab: {bad[:200]}. Change the commands so that they work.{hint(bad)}")
            elif masked and not s.get("expect_error"):
                probs.append(f"Step {n} prints an error from `{masked.split(':', 1)[0]}`: {masked[:200]}. A command failed and `|| true` or a pipe hid it. Change the command so that it works.{hint(masked)}")
            elif len(s.get("expect", "")) >= 3 and re.sub(r"\s+", " ", s["expect"]) not in re.sub(r"\s+", " ", text) and n < len(d["steps"]):
                s["expect"] = ""  # a wrong guess about a middle step is dropped; the editor rewrites the words against the real output
            elif len(s.get("expect", "")) >= 3 and re.sub(r"\s+", " ", s["expect"]) not in re.sub(r"\s+", " ", text):
                shown = "\n".join(lines[:6]) or "(nothing)"
                probs.append(f"Step {n}: you said its output would contain {s['expect']!r}, but the lab printed:\n{shown}\nSo the commands do not do what you think. Fix the commands; change `expect` only if the commands were right and your prediction was wrong.")
            elif re.search(r"\bwarning:", text):
                bad = next(l for l in lines if "warning:" in l)
                probs.append(f"Step {n}: the compiler warns: {bad[:200]}. Fix the code so that it builds with no warnings.{hint(bad)}")
            if any(len(l) > 200 for l in lines):
                probs.append(f"Step {n} prints a very long line (a whole web page, or a blob). Show less: for a web request print only the status with `curl -s -o /dev/null -w '%{{http_code}}\\n' URL`, or cut the output down with `head -c 300` or `cut -c1-100`.")
            if len(lines) > 30 or len(text) > 2600:
                probs.append(f"Step {n} prints {len(lines)} lines; show at most about 15 (pipe through head, grep or cut).")
            if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text) or "\ufffd" in text:
                probs.append(f"Step {n} prints raw binary or control characters; look at binary data with xxd or strings instead of cat.")
            if "```" in text or LIQUID.search(text):
                probs.append(f"Step {n} prints text the site cannot show (``` or two curly brackets); choose different data.")
            stable, wild = self.stabilise(text, out2[i])
            if stable is None or (lines and wild > max(2, len(lines) * 0.4)):
                probs.append(f"Step {n} prints something different on every run; use fixed data and filter out addresses, times and process IDs.")
                stable = text
            printing += bool(lines)
            expected.append(stable)
        d.pop("_failures", None)
        if len(shown_errors) > 1:
            probs.append(f"Steps {', '.join(shown_errors)} all end in an error. At most one step may show an error on purpose; make the others work.")
        # A step may be silent (it writes a file, starts a service): a failing command is caught by its exit status, not by its output.
        if expected and not expected[-1]:
            probs.append("The last step prints nothing. End the tutorial with a command that shows the result: `cat FILE`, `grep`, or running the program.")
        elif sum(1 for e in expected if e) < 2:
            probs.append("Only one step prints anything. At least two steps, including the last, must end with a command that shows a result: `cat FILE`, `ls -1`, `grep`, or running the program.")
        return probs, expected

    def words_problems(self, item: Item | None, d: dict, plan: dict) -> list[str]:
        template = next((t for t in self.templates if t["id"] == plan.get("template")), None)
        return self.prose_problems(item, d) + grounded(d, plan) + misconceptions(d, template)

    def check_words(self, item: Item, draft: dict) -> Check:
        """Template mode: the model wrote words for a lab that has already run; check the words against it."""
        plan = self.plan(item)
        d = self.assemble(draft, plan)
        draft.clear()
        draft.update(d)  # from here on the engine carries the whole tutorial: words and commands
        probs = []
        if len(d["steps"]) != len(plan["steps"]):
            probs.append(f"Give exactly {len(plan['steps'])} steps, one for each block of commands, in the same order.")
        probs += self.words_problems(item, d, plan)
        return Check(probs, {"raw": plan["raw"], "expected": plan["expected"]})

    # ------------------------------------------------------------------ writing
    def render(self, item: Item, d: dict, expected: list[str], stamp: dict, digest: str) -> str:
        up = "../" if item.path.name == "index.md" else "../../"
        out = [f"### Tutorial: {d['title']}", "", f"This exercise runs in the [practice lab]({up}{LAB_ANCHOR}) and uses only what you build there. {d['intro']}", ""]
        for i, s in enumerate(d["steps"]):
            cmds = s["commands"] if i else f"mkdir ~/{d['workdir']} && cd ~/{d['workdir']}\n{s['commands']}"
            out += [f"**Step {i + 1}: {s['label']}.** {s['explain']}", "", "```bash", cmds, "```", ""]
            if expected[i]:
                out += ["```text", expected[i], "```", ""]
        template = (item.data.get("plan") or {}).get("template")
        out += [f"**Try it yourself.** {d['try_it']}", "", f"<!-- tutorial:generated loop=localloop task=wargames-tutorials model={stamp['model'].split(':')[0]} input={digest}" + (f" template={template}" if template else "") + " -->", ""]
        return "\n".join(out) + "\n"

    def apply(self, item: Item, draft: dict, check: Check, stamp: dict) -> None:
        p = self.parts(item)
        item.data["before"] = p["text"]
        text = p["text"]
        if p["tutorial"]:
            text = text.replace(p["tutorial"], "", 1)
        guide_end = text.index(self.V.END)
        nav = text.rfind('\n<nav class="sg-nav"', 0, guide_end)
        at = (nav if nav != -1 else text.rfind("\n</section>", 0, guide_end)) + 1
        new = text[:at] + self.render(item, draft, check.evidence["expected"], stamp, p["input"]) + text[at:]
        tmp = item.path.with_name("." + item.path.name + ".localloop")
        tmp.write_text(new, encoding="utf-8")
        os.replace(tmp, item.path)

    def verify(self, item: Item) -> list[str]:
        ns = argparse.Namespace(pages_dir=self.pages.resolve(), require=True, static=False, show=False, engine=self.engine, image=self.image, timeout=self.lab_timeout + 60)
        res = self.V.check_page(item.path, ns)
        probs = [f"After the page was written, the replay check said: {e[:400]}" for e in res.errors]
        lint = subprocess.run([sys.executable, str(self.repo / "tools" / "unwrap-prose.py"), "--check", str(item.path)], capture_output=True, text=True)
        if lint.returncode != 0:
            probs.append("The words are not one paragraph per line: " + (lint.stdout + lint.stderr).strip()[:200])
        return probs

    def revert(self, item: Item) -> None:
        before = item.data.get("before")
        if before is not None:
            item.path.write_text(before, encoding="utf-8")

    def selftest(self) -> int:
        """Every template option runs cleanly in the lab; every worked example passes the checks it is held up as an example of."""
        failed = self.selftest_templates()
        if not getattr(self.opts, "template", None):
            failed += self.selftest_words() + self.selftest_invent()
        return failed

    def selftest_templates(self) -> int:
        pats = getattr(self.opts, "template", None) or ["*"]
        show = getattr(self.opts, "show_output", False)
        jobs = [(t, i) for t in self.templates if any(fnmatch.fnmatch(t["id"], pat) for pat in pats) for i in range(len(t["option"]))]

        def one(job: tuple[dict, int]) -> tuple[dict, int, list[str], list[str], list[str]]:
            t, i = job
            d = render_template(t, t["option"][i])
            probs, raw, expected = self.command_problems(None, d), [], []
            if not probs:
                probs, raw, expected = self.run_lab(d)
            return t, i, probs, raw, expected

        failed = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for t, i, probs, raw, expected in pool.map(one, jobs):
                print(f"template {t['id']}#{i + 1}: {'ok' if not probs else 'FAIL'}", flush=True)
                for problem in probs:
                    print(f"   {problem}")
                if show or probs:
                    for n, out in enumerate(expected or raw, 1):
                        print(f"   step {n}: " + (out.replace("\n", "\n           ") or "(nothing)"))
                failed += bool(probs)
        print(f"{len(jobs)} template option(s) in {len({t['id'] for t, _ in jobs})} template(s): {failed} failed")
        return failed

    def selftest_words(self) -> int:
        t = next((t for t in self.templates if t["id"] == WORDS_EXAMPLE["template"]), None)
        if t is None:
            print(f"words example: FAIL (no template {WORDS_EXAMPLE['template']!r})")
            return 1
        plan = render_template(t, t["option"][WORDS_EXAMPLE["option"] - 1])
        probs, _, expected = self.run_lab(plan)
        if not probs and expected != WORDS_EXAMPLE["outputs"]:
            probs = ["the example's stored output no longer matches what the lab prints; update WORDS_EXAMPLE['outputs']"]
            for n, (want, got) in enumerate(zip(WORDS_EXAMPLE["outputs"], expected), 1):
                if want != got:
                    probs.append(f"step {n} now prints: {got!r}")
        if not probs:
            for st, out in zip(plan["steps"], expected):
                st["output"] = out
            words = self.assemble(WORDS_EXAMPLE["answer"], plan)
            probs = self.words_problems(None, words, plan)
        print(f"words example: {'ok' if not probs else 'FAIL'}")
        for problem in probs:
            print(f"   {problem}")
        return bool(probs)

    def selftest_invent(self) -> int:
        """Invent mode's worked examples pass the checks they are held up as examples of."""
        mode, self.mode = self.mode, "invent"
        try:
            return self._selftest_invent()
        finally:
            self.mode = mode

    def _selftest_invent(self) -> int:
        failed = 0
        for name, (_, answer) in (("shell", EXAMPLE_SHELL), ("web", EXAMPLE_WEB), ("binary", EXAMPLE_BINARY)):
            draft = json.loads(json.dumps(answer))
            chk = self.check(Item(id=f"example/{name}", group="example", path=self.pages / "index.md"), draft)
            print(f"example {name}: {'ok' if not chk.problems else 'FAIL'}")
            for p in chk.problems:
                print(f"   {p}")
            for i, out in enumerate(chk.evidence.get("expected", []), 1):
                print(f"   step {i}: " + (out.replace("\n", "\n           ") or "(nothing)"))
            failed += bool(chk.problems)
        return failed


TASK = WargamesTutorials
