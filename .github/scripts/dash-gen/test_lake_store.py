#!/usr/bin/env python3
"""
Tests for lake_store.py — a reader that cannot write, and one writer at a time.

The failure behind it needs two kernels (macOS and the Docker VM), which a test
cannot have. What it can hold is each rule that keeps the two apart, with the
other side played by a lock file whose `where` is another machine:

  * a reader changes nothing, creates nothing and leaves a live journal alone;
  * a second writer waits, says who it waits for, and gives up without writing;
  * a lock is taken over from a process that is gone, or one that stood still
    while the waiter watched, never from one that still beats, and by one waiter;
  * a writer that was frozen through a takeover writes nothing more;
  * real processes writing at once lose nothing, and the file stays whole;
  * nothing in the hub opens the lake for writing except through lake_store.

No network, no Docker. Run: python3 .github/scripts/dash-gen/test_lake_store.py
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lake_store as ls  # noqa: E402

ELSEWHERE = {"token": "theirs", "pid": 4242, "where": "the-other-side", "command": "dash-gen lake sync",
             "since": "2026-11-27T05:12:38Z"}


@contextlib.contextmanager
def _lake(**timing):
    """A scratch lake with one table, and lake_store's clocks turned down."""
    tmp, saved = Path(tempfile.mkdtemp()), {k: getattr(ls, k) for k in timing | {"POLL_S": 0}}
    for k, v in ({"POLL_S": 0.01} | timing).items():
        setattr(ls, k, v)
    try:
        db = tmp / "fleet.sqlite"
        with contextlib.closing(ls.open_writer(db)) as conn:
            conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, body TEXT)")
            conn.commit()
        yield db
    finally:
        for k, v in saved.items():
            setattr(ls, k, v)
        shutil.rmtree(tmp, ignore_errors=True)


def _busy(fn) -> str:
    try:
        fn()
    except ls.LakeBusy as exc:
        return str(exc)
    raise AssertionError("expected LakeBusy")


def _rows(db: Path) -> int:
    with contextlib.closing(ls.open_reader(db)) as conn:
        return conn.execute("SELECT COUNT(*) FROM t").fetchone()[0]


def test_a_reader_changes_nothing_and_creates_nothing():
    with _lake() as db:
        before = db.read_bytes()
        with contextlib.closing(ls.open_reader(db)) as conn:
            for sql in ("INSERT INTO t (body) VALUES ('x')", "CREATE TABLE u (id)", "DROP TABLE t"):
                try:
                    conn.execute(sql)
                    raise AssertionError(f"a reader ran {sql}")
                except sqlite3.OperationalError as exc:
                    assert "readonly" in str(exc), exc
        assert db.read_bytes() == before and [p.name for p in db.parent.iterdir()] == [db.name]
        try:
            ls.open_reader(db.with_name("absent.sqlite"))
            raise AssertionError("a reader opened a lake that is not there")
        except sqlite3.OperationalError:
            assert not db.with_name("absent.sqlite").exists()


def test_a_reader_leaves_the_other_sides_journal_alone():
    """The other side's transaction as this side sees it: its journal, and no lock. A read-write open takes that
    for a crash and rolls it back under the writer, so the plain open is run too, to show the case is the real one."""
    with _lake() as db:
        writer = ls.open_writer(db)
        writer.execute("PRAGMA cache_size = 2")             # so the open transaction reaches the file
        writer.executemany("INSERT INTO t (body) VALUES (?)", [("x" * 900,)] * 400)
        seen = db.parent / "seen"
        seen.mkdir()
        for name in (db.name, db.name + "-journal"):
            shutil.copy(db.parent / name, seen / name)
        writer.close()
        journal = seen / (db.name + "-journal")
        before = (seen / db.name).read_bytes(), journal.read_bytes()
        assert "middle of a write" in _busy(lambda: ls.open_reader(seen / db.name))
        assert ((seen / db.name).read_bytes(), journal.read_bytes()) == before
        with contextlib.closing(sqlite3.connect(seen / db.name)) as conn:
            assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
        assert not journal.exists(), "the plain open did not roll back: this test no longer shows the hazard"


def test_a_second_writer_waits_names_the_first_and_writes_nothing():
    with _lake() as db:
        first = ls.open_writer(db)
        first.execute("INSERT INTO t (body) VALUES ('first')")
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            why = _busy(lambda: ls.open_writer(db, wait=0.05))
        assert f"pid {os.getpid()}" in why and str(db.with_name(ls.LOCK_NAME)) in why, why
        assert said.getvalue().count("waiting for its other writer") == 1, said.getvalue()
        first.commit()
        threading.Timer(0.15, lambda: ls.WriterLock.release(first.lock)).start()
        with contextlib.redirect_stderr(io.StringIO()), contextlib.closing(ls.open_writer(db, wait=5)) as second:
            assert second.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
        assert not db.with_name(ls.LOCK_NAME).exists()


def test_a_process_that_ends_without_closing_does_not_keep_the_lake():
    code = ("import os, sys; sys.path.insert(0, sys.argv[1]); import lake_store as ls\n"
            "c = ls.open_writer(sys.argv[2]); c.execute(\"INSERT INTO t (body) VALUES ('never committed')\")\n")
    with _lake() as db:
        lock = db.with_name(ls.LOCK_NAME)
        for how, left in (("raise ValueError", False), ("os._exit(9)", True)):      # an error, then a kill
            ended = subprocess.run([sys.executable, "-c", code + how, str(HERE), str(db)], capture_output=True)
            assert ended.returncode and lock.exists() is left, (how, ended.stderr)
            ls.open_writer(db, wait=0).close()              # either way the next writer has it at once
            assert _rows(db) == 0 and not lock.exists(), how


def test_a_lock_whose_process_is_gone_is_taken_over_at_once():
    with _lake() as db:
        gone = subprocess.Popen([sys.executable, "-c", ""])
        gone.wait()
        db.with_name(ls.LOCK_NAME).write_text(json.dumps(ELSEWHERE | {"where": ls._here(), "pid": gone.pid}))
        ls.open_writer(db, wait=0).close()
        # the same pid number in another machine or container says nothing about that process
        db.with_name(ls.LOCK_NAME).write_text(json.dumps(ELSEWHERE | {"pid": gone.pid}))
        with contextlib.redirect_stderr(io.StringIO()):
            assert "the-other-side" in _busy(lambda: ls.open_writer(db, wait=0.1))


def test_the_other_side_keeps_the_lake_while_it_beats_and_loses_it_when_it_stops():
    with _lake(STALE_S=0.4) as db:
        lock, stop = db.with_name(ls.LOCK_NAME), threading.Event()
        lock.write_text(json.dumps(ELSEWHERE))
        os.utime(lock, (1, 1))                              # its clock is decades off: only a change counts

        def beat():
            while not stop.wait(0.05):
                os.utime(lock)
        thread = threading.Thread(target=beat)
        thread.start()
        with contextlib.redirect_stderr(io.StringIO()):
            assert "lake sync" in _busy(lambda: ls.open_writer(db, wait=1.2))
            stop.set()
            thread.join()
            started = time.monotonic()
            ls.open_writer(db, wait=5).close()
        assert time.monotonic() - started >= 0.4, "taken over without watching it stand still"


def test_one_waiter_takes_a_dead_lock_over():
    with _lake(STALE_S=0.3, BEAT_S=0.02) as db:             # the winner beats, so it is not taken over in turn
        for _ in range(5):
            db.with_name(ls.LOCK_NAME).write_text(json.dumps(ELSEWHERE))
            got, start = [], threading.Barrier(6)

            def take(got=got, start=start):
                lock = ls.WriterLock(db.parent)
                start.wait()
                with contextlib.suppress(ls.LakeBusy):
                    lock.acquire(wait=0.8)
                    got.append(lock)
            threads = [threading.Thread(target=take) for _ in range(6)]
            with contextlib.redirect_stderr(io.StringIO()):
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            assert len(got) == 1, f"{len(got)} writers hold the lake"
            got[0].release()


def test_a_writer_frozen_through_a_takeover_writes_nothing_more():
    with _lake(STALE_S=0.2, BEAT_S=60) as db:               # BEAT_S=60: a process that is not running
        frozen = ls.open_writer(db)
        frozen.execute("INSERT INTO t (body) VALUES ('before the freeze')")
        frozen.commit()
        frozen.lock._confirmed -= 1
        frozen.execute("INSERT INTO t (body) VALUES ('nobody came')")       # still its own: it goes on
        frozen.commit()
        with contextlib.redirect_stderr(io.StringIO()):
            other = ls.open_writer(db, wait=5)
        frozen.lock._confirmed -= 1
        for write in (lambda: frozen.execute("INSERT INTO t (body) VALUES ('x')"), frozen.commit,
                      lambda: frozen.executemany("INSERT INTO t (body) VALUES (?)", [("x",)]),
                      lambda: frozen.executescript("DELETE FROM t")):
            assert "took its place" in _busy(write)
        frozen.close()
        assert db.with_name(ls.LOCK_NAME).exists(), "the frozen writer removed its successor's lock"
        other.close()
        assert _rows(db) == 2


def test_processes_that_write_at_once_lose_nothing():
    with _lake() as db:
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import lake_store as ls; ls.POLL_S = 0.01\n"
                "for i in range(15):\n"
                "    c = ls.open_writer(sys.argv[2])\n"
                "    c.executemany('INSERT INTO t (body) VALUES (?)', [('x' * 700,)] * 20); c.commit(); c.close()\n")
        procs = [subprocess.Popen([sys.executable, "-c", code, str(HERE), str(db)], stderr=subprocess.PIPE)
                 for _ in range(4)]
        errs = [p.communicate(timeout=60)[1].decode() for p in procs]
        assert [p.returncode for p in procs] == [0] * 4, errs
        assert _rows(db) == 4 * 15 * 20
        with contextlib.closing(ls.open_reader(db)) as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_an_older_lake_reads_as_todays_and_stays_as_it_is():
    with _lake() as db:
        with contextlib.closing(ls.open_writer(db)) as conn:
            conn.execute("INSERT INTO t (body) VALUES ('kept')")
            conn.commit()
        before = db.read_bytes()

        def today(conn):
            conn.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY, body TEXT, added TEXT); CREATE TABLE u (id, n)")
        with contextlib.closing(ls.open_reader(db, today)) as conn:
            assert dict(conn.execute("SELECT * FROM t").fetchone()) == {"id": 1, "body": "kept", "added": None}
            assert conn.execute("SELECT COUNT(n) FROM u").fetchone()[0] == 0
        assert db.read_bytes() == before


def test_the_command_line_says_who_is_writing_in_one_line():
    import dash_gen
    with _lake(WAIT_S=0.05) as db:
        said, holder = io.StringIO(), ls.open_writer(db)
        with contextlib.redirect_stderr(said):
            code = dash_gen.main(["lake", "--lake", str(db.parent), "assist", "--audit", "/nowhere", "--ledger", "/nowhere"])
        holder.close()
        assert code == 1 and "another writer" in said.getvalue() and "Traceback" not in said.getvalue(), said.getvalue()


def test_nothing_else_opens_the_lake_for_writing():
    """A plain sqlite3.connect() is a read-write open. twindash keeps a database of its own."""
    root = HERE.parents[2]
    found = [f"{p.relative_to(root)}:{n}" for base in (HERE, root / "tools") for p in base.rglob("*.py")
             if not p.name.startswith("test_") and p.name != "lake_store.py"
             and not {"node_modules", "twindash"} & set(p.parts)
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"sqlite3\.connect\(", line) and "uri=True" not in line and ":memory:" not in line]
    assert not found, f"open the lake with lake_store.open_reader or open_writer: {found}"


def main() -> int:
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ✓ {name}")
            except Exception as exc:  # noqa: BLE001 — a raise is a failed test, and the rest still run
                failures += 1
                print(f"  ✗ {name}: {exc.__class__.__name__}: {exc}")
    print(f"{'FAIL' if failures else 'OK'} — lake_store tests")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
