"""Steam: is the client running, and which games (SteamLaunch AppId=… in a process's command line), named from
the libraries' appmanifest files."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ..util import read


def steam(libraries: list[str]) -> dict:
    client, games = False, set()
    me = str(os.getpid())
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or p.name == me:
            continue
        if read(p / "comm") == "steam":
            client = True
        try:
            cmd = (p / "cmdline").read_bytes()
        except OSError:
            continue
        if b"SteamLaunch" in cmd:
            m = re.search(rb"AppId=(\d+)", cmd)
            if m:
                games.add(m.group(1).decode())
    libs = [Path(os.path.expanduser(lib)) for lib in libraries]
    names = []
    for app in sorted(games):
        name = app
        for lib in libs:
            m = re.search(r'"name"\s+"([^"]+)"', read(lib / f"appmanifest_{app}.acf"))
            if m:
                name = f"{m.group(1)} ({app})"
                break
        names.append(name)
    return {"client": client, "games": names}
