#!/usr/bin/env python3
"""
lake_store — the two ways to open `.dash-lake/fleet.sqlite`: a reader that
cannot write, and the one writer.

Why SQLite's own locks are not enough here: the file is shared between macOS
and the Docker VM, and a lock taken on one side is not seen on the other. Two
writers, one on each side, each believe they are alone and damage the file. That
is how the Mac's lake became "database disk image is malformed" on 2026-11-27
(a container's `lake sync` beside the native daily job), and it reproduces in
seconds on a scratch file. A reader is not harmless either: one opened
read-write that finds the other side's journal takes it for a crash and rolls a
live transaction back.

So:

  open_reader   `mode=ro`. It never creates, migrates, stamps or recovers.
  open_writer   holds `writer.lock` beside the lake for as long as it is open.
                Creating a file exclusively IS atomic across that boundary.

The lock is a lease. Its holder touches the file every BEAT_S; a waiter takes it
over only when the holder's process is gone (same machine) or when the waiter has
itself watched the file stand still for STALE_S, on a clock that does not run
while the machine sleeps, so a nap or a skewed clock never looks like a death. A
holder that was frozen past half of that confirms the lock is still its own
before it writes again. (Not covered: a whole VM paused with its clock stopped,
which notices at its next beat, up to BEAT_S after it resumes.)

Standard library only, and it imports nothing of the hub's: fleet_lake.py and
content_atlas.py both open the lake through it.
"""
from __future__ import annotations

import atexit
import contextlib
import json
import os
import platform
import sqlite3
import sys
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable
from pathlib import Path

LOCK_NAME = "writer.lock"
LOCK_TIMEOUT_S = 60     # how long sqlite waits for a lock it can see
BEAT_S = 5.0            # how often the holder touches the lock file
STALE_S = 60.0          # how long a waiter watches it stand still before taking it over
WAIT_S = 90.0           # how long a writer waits for its turn: past STALE_S, so a dead holder is outlived
POLL_S = 0.5


class LakeBusy(sqlite3.OperationalError):
    """Another program is writing the lake (or took this one's place while it was frozen)."""


def _here() -> str:
    """This process-id space: a pid says nothing about a process in another machine or container."""
    try:
        return f"{platform.node()} {os.readlink('/proc/self/ns/pid')}"
    except OSError:                                      # not Linux
        return platform.node()


def _gone(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:                                      # alive, and someone else's
        return False
    return False


class WriterLock:
    """`writer.lock` in the lake's directory, held by one process on either side of the VM boundary."""

    def __init__(self, lake_dir: Path):
        self.path = Path(lake_dir) / LOCK_NAME
        self.token = uuid.uuid4().hex
        self._confirmed = 0.0
        self._stop = threading.Event()

    def acquire(self, wait: float) -> None:
        start = since = time.monotonic()
        seen, told = None, False
        while not self._create():
            stamp, holder = self._read()
            if stamp is None:                            # released between the two calls
                continue
            now = time.monotonic()
            if stamp != seen:
                seen, since = stamp, now
            if (holder.get("where") == _here() and _gone(holder.get("pid"))) or now - since >= STALE_S:
                if self._remove_stale(stamp):
                    continue
            if now - start >= wait:
                raise LakeBusy(f"the lake has another writer: {_name(holder)}. Try again when it finishes "
                               f"(if nothing is writing, remove {self.path}*)")
            if not told:
                sys.stderr.write(f"lake: waiting for its other writer, {_name(holder)}\n")
                told = True
            time.sleep(POLL_S)
        self._confirmed = time.monotonic()
        threading.Thread(target=self._beat, name="lake-writer-lock", daemon=True).start()

    def _create(self) -> bool:
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w") as fh:
            json.dump({"token": self.token, "pid": os.getpid(), "where": _here(),
                       "command": " ".join([Path(sys.argv[0]).name, *sys.argv[1:4]]),
                       "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, fh)
        return True

    def _read(self) -> tuple[tuple | None, dict]:
        """(what changes with every beat and every holder, the holder's own words)."""
        try:
            mtime = self.path.stat().st_mtime_ns
            text = self.path.read_text()
        except FileNotFoundError:
            return None, {}
        try:
            holder = json.loads(text)
        except ValueError:                               # created a moment ago, not filled in yet
            holder = {}
        holder = holder if isinstance(holder, dict) else {}
        return (holder.get("token"), mtime), holder

    def _remove_stale(self, stamp: tuple) -> bool:
        """Remove the lock that carries `stamp`, and no other. One waiter at a time decides that, or the
        second would remove the lock the first has just taken."""
        guard = self.path.with_name(LOCK_NAME + ".takeover")
        try:
            os.close(os.open(guard, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            return False
        try:
            if self._read()[0] == stamp:
                self.path.unlink(missing_ok=True)
            return True
        finally:
            guard.unlink(missing_ok=True)

    def _beat(self) -> None:
        while not self._stop.wait(BEAT_S):
            with contextlib.suppress(LakeBusy):          # lost, or one failed read: check() tells the writing thread
                self.confirm()

    def confirm(self) -> None:
        """Touch the lock if it is still this process's, else refuse."""
        now = time.monotonic()
        try:
            mine = self._read()[1].get("token") == self.token
            if mine:
                os.utime(self.path)
        except OSError:
            mine = False
        if not mine:
            raise LakeBusy("this writer stood still so long that another took its place: nothing more is written")
        self._confirmed = now

    def check(self) -> None:
        """Before every statement. Free while the beat runs; a process that was frozen looks again first."""
        if time.monotonic() - self._confirmed > STALE_S / 2:
            self.confirm()

    def release(self) -> None:
        self._stop.set()
        try:
            if self._read()[1].get("token") == self.token:
                self.path.unlink(missing_ok=True)
        except OSError:
            pass                                         # the lake's directory went first (a test's temp dir)


def _name(holder: dict) -> str:
    if not holder:
        return "one that has only just started"
    return (f"`{holder.get('command')}`, pid {holder.get('pid')} on "
            f"{str(holder.get('where')).split(' ')[0]}, since {holder.get('since')}")


class LakeWriter(sqlite3.Connection):
    """The lake's one writer. Closing it gives the lock back, and the end of the process closes it. Dropping the
    last reference does not: a sqlite3 connection refers to itself, so it is freed whenever the collector runs."""

    lock: WriterLock | None = None

    def _checked(self) -> None:
        if self.lock:
            self.lock.check()

    def execute(self, *args):
        self._checked()
        return super().execute(*args)

    def executemany(self, *args):
        self._checked()
        return super().executemany(*args)

    def executescript(self, *args):
        self._checked()
        return super().executescript(*args)

    def commit(self):
        self._checked()
        return super().commit()

    def close(self):
        super().close()                                  # an unfinished transaction is rolled back under the lock
        lock, self.lock = self.lock, None
        if lock:
            atexit.unregister(self.close)
            lock.release()


def open_writer(db: Path | str, wait: float | None = None) -> LakeWriter:
    """The lake for writing, alone. Raises LakeBusy when another writer keeps it past `wait` seconds."""
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    lock = WriterLock(db.parent)
    lock.acquire(WAIT_S if wait is None else wait)
    try:
        # Not WAL: its shared-memory index does not work across the VM boundary either.
        conn = sqlite3.connect(str(db), timeout=LOCK_TIMEOUT_S, factory=LakeWriter)
    except BaseException:
        lock.release()
        raise
    conn.lock = lock
    atexit.register(conn.close)
    conn.row_factory = sqlite3.Row
    return conn


def open_reader(db: Path | str, schema: Callable[[sqlite3.Connection], object] | None = None) -> sqlite3.Connection:
    """The lake for reading. Nothing done with this connection can change the file or create one.

    `schema` builds today's tables in the connection it is given. With it, a lake an older version made reads
    as if it had them: see _fill_in."""
    conn = sqlite3.connect(f"file:{urllib.parse.quote(str(db))}?mode=ro", uri=True, timeout=LOCK_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.OperationalError as exc:
        conn.close()
        if "readonly" in str(exc).lower():               # a journal only a writer may settle
            raise LakeBusy("the lake is in the middle of a write, or a writer stopped in one: try again in a "
                           "moment. If it stays, the next `tools/dash lake sessions` settles it") from exc
        raise
    if schema:
        with contextlib.closing(sqlite3.connect(":memory:")) as today:
            schema(today)
            _fill_in(conn, today)
    return conn


def _fill_in(conn: sqlite3.Connection, schema: sqlite3.Connection) -> None:
    """Lay what an older lake lacks over a reader: `schema`'s missing tables as empty ones, its missing
    columns as NULL. They are TEMP objects, seen by this connection alone; the next writer migrates the file."""
    for (table,) in schema.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        want = [r[1] for r in schema.execute(f"PRAGMA table_info({table})")]
        have = {r[1] for r in conn.execute(f"PRAGMA main.table_info({table})")}
        missing = [c for c in want if c not in have]
        if not have:
            conn.execute(f"CREATE TEMP TABLE {table} ({', '.join(want)})")
        elif missing:
            nulls = ", ".join(f"NULL AS {c}" for c in missing)
            conn.execute(f"CREATE TEMP VIEW {table} AS SELECT *, {nulls} FROM main.{table}")
