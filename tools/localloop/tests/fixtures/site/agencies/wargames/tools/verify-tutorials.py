"""A stand-in for the site's verifier (agencies/wargames/tools/verify-tutorials.py in lifehacker), for offline tests.

It carries only the names the task reads without running a lab. The real module also replays tutorials in a
container; nothing in tests/ does that (`localloop.py selftest` does, against the real site)."""
import re

START = "<!-- study-guide:start -->"
END = "<!-- study-guide:end -->"
DEFAULT_IMAGE = "wargames-lab:latest"
GAME_HOST = re.compile(r"overthewire\.org|\b(?:bandit|natas|krypton|leviathan|narnia|behemoth|utumno|maze|manpage|vortex|drifter|formulaone|semtex|blacksun)\d+\b", re.I)
PASS_FILE = re.compile(r"/etc/[a-z0-9]+_pass\b")
PASSWORDISH = re.compile(r"\b(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{32}\b")
